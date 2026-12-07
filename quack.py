import os
import queue
import sqlite3
import sys
import threading
import time
import tkinter as tk
from contextlib import closing
from tkinter import messagebox

from quack_audio import Microphone, Speech, playback_ready, transcription_ready
from quack_chat import OllamaChat, speech_pieces, split_sentences
from quack_clock import clock_reply
from quack_config import PIPER_ENGINE, load_settings, save_settings
from quack_context import relevant_entries
from quack_expression import wants_slower_repeat
from quack_feedback import AwakeMusic, play_wake_cue
from quack_hands_free import PAUSE_SECONDS, SAMPLE_RATE, HandsFreeListener
import quack_log
from quack_history import load_history, save_history
from quack_notebook import Notebook
from quack_notebook_window import NotebookWindow
from quack_playback import ReplyPlayback, prefetch_sentences
from quack_preferences import Preferences
from quack_reminder_alert import ReminderAlert
import quack_timing
from quack_theme import (
    BODY, BORDER, DECK, DECK_EDGE, DECK_MUTED, DECK_TEXT, DISPLAY, INK,
    LABEL, LIGHT_ACCENT, LIVE, MUTED, PAPER, PAUSED, REST, SLEEP, SOFT, WHITE,
)
from quack_wake import WakeGate
from quack_shell import DesktopShell
from quack_windows import SingleInstance, set_start_with_windows


BUSY_POLL_MS = 40
IDLE_POLL_MS = 250
MAX_REMINDER_WAIT = 60  # Also covers the PC waking from sleep or its clock changing.
AWAKE_KEEP_ALIVE = "1h"  # With the compressed voice, "Go to sleep" unloads the chat model sooner.


class Quack:
    def __init__(self, root, instance=None):
        self.root = root
        self.instance = instance
        self.settings = load_settings()
        quack_log.enabled = self.settings.setup_write_log
        self.chat = OllamaChat(self.settings.chat_model)
        self.notebook = Notebook()
        self.notebook.planner.default_time = self.settings.default_reminder_time
        self.notebook_window = None
        self.reminder_alert = None
        self.microphone = Microphone()
        self.speech = Speech(self.settings, on_notice=lambda note: self.events.put(("NOTICE", note)))
        self.events = queue.Queue()
        self.place_chat_model()
        self.awake_music = AwakeMusic(lambda error: self.events.put(("music_error", error)))
        self.status = tk.StringVar(root)
        self.selected_mode = tk.StringVar(root, "manual")
        self.speak_enabled = tk.BooleanVar(root, value=True)
        self.audio_ready = transcription_ready(self.settings)
        self.voice_ready = playback_ready(self.settings)
        self.recording = False
        self.click_recording = False
        self.press_event_time = 0
        self.capture_timer = None
        self.hands_free_enabled = False
        self.wake_gate = None
        self.preferences = None
        self.settings_active = False
        self.hands_free_listener = None
        self.reply_playback = None
        self.reply_listener = None
        self.hands_free_speaking = False
        self.resume_timer = None
        self.busy = False
        self.phase = ""
        self.empty = True
        self.live_reply = False
        self.last_reply = ""
        self.closed = threading.Event()
        self.shell = None
        self.told_about_tray = False
        self.build()
        self.set_ready()
        self.check_notebook()
        self.restore_chat()
        self.start_desktop_shell()
        if self.settings.start_with_windows:
            self.update_sign_in_entry()  # Keeps the path right if the folder was moved.
        self.poll_timer = self.root.after(BUSY_POLL_MS, self.poll)
        threading.Thread(target=self.watch_reminders, daemon=True).start()

    def place_chat_model(self):
        """Choose whether the chat model uses the GPU, which depends on the voice that will speak."""
        settings = self.settings
        if settings.compressed_voice_selected:
            # The compressed voice leaves room for it. The standard voice does not.
            self.chat.cpu_only = not self.speech.streaming
        else:
            self.chat.cpu_only = settings.qwen_cuda_voice and settings.cpu_chat_for_qwen_cuda
        self.chat.keep_alive = AWAKE_KEEP_ALIVE if settings.compressed_voice_selected else "5m"

    def warm_up(self):
        """Load the models for a conversation that is about to start."""
        if not self.speech.streaming:
            return
        self.place_chat_model()
        if self.speak_enabled.get():
            self.speech.preload()
        threading.Thread(target=self.chat.preload, daemon=True).start()

    def resume_models(self):
        """Opening Settings closed the voice. Load it again if a conversation is still on."""
        if self.hands_free_enabled and (self.wake_gate is None or self.wake_gate.awake):
            self.warm_up()

    def release_models(self):
        """Hand the GPU back when the compressed voice and the chat model are not wanted."""
        if not self.settings.compressed_voice_selected:
            return
        self.speech.release()
        threading.Thread(target=self.chat.unload, daemon=True).start()

    def check_notebook(self):
        try:
            self.notebook.prepare()
        except (OSError, sqlite3.Error) as error:
            self.append("NOTICE", f"Quack couldn’t open the local notebook. {error}")
            return
        if self.notebook.newer_schema:
            self.append("NOTICE", "Your notebook was saved by a newer Quack. Update Quack on this PC.")

    def build(self):
        root = self.root
        root.title("Quack")
        root.geometry("750x720")
        root.minsize(540, 590)
        root.configure(background=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close_window)
        root.bind("<Escape>", self.cancel_capture)

        shell = tk.Frame(root, bg=PAPER, padx=24, pady=18)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(3, weight=1)
        header = tk.Frame(shell, bg=PAPER)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        self.new_chat = self.button(header, "New chat", self.clear_chat)
        self.new_chat.pack(side="right", anchor="n", pady=(8, 0))
        self.settings_button = self.button(header, "Settings", self.open_preferences)
        self.settings_button.pack(side="right", anchor="n", padx=(0, 7), pady=(8, 0))
        mark = tk.Canvas(header, width=44, height=44, bg=PAPER, highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        mark.create_oval(0, 0, 44, 44, fill=LIGHT_ACCENT, outline="")
        mark.create_oval(9, 22, 33, 34, fill=INK, outline="")
        mark.create_oval(19, 11, 34, 28, fill=INK, outline="")
        mark.create_polygon(31, 17, 39, 20, 31, 23, fill=INK)
        mark.create_oval(27, 15, 30, 18, fill=LIGHT_ACCENT, outline="")
        title = tk.Frame(header, bg=PAPER)
        title.pack(side="left", fill="x", expand=True)
        tk.Label(title, text="Quack", font=("Georgia", 27, "bold"), fg=INK, bg=PAPER).pack(anchor="w")
        self.model_label = tk.Label(title, text=self.chat.model, font=LABEL, fg=MUTED, bg=PAPER,
                                   wraplength=250, justify="left")
        self.model_label.pack(anchor="w")
        title.bind("<Configure>", lambda event: self.model_label.configure(wraplength=max(100, event.width - 6)))

        modes = tk.Frame(shell, bg=SOFT, padx=4, pady=4)
        modes.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.mode_buttons = {}
        for column, (key, label) in enumerate((('manual', 'Manual'), ('hands-free', 'Hands-free'), ('wake', 'Wake mode'))):
            modes.columnconfigure(column, weight=1, uniform="mode")
            mode = tk.Radiobutton(
                modes, text=label, value=key, variable=self.selected_mode, command=self.choose_mode,
                indicatoron=False, selectcolor=DECK, activebackground=LIGHT_ACCENT, activeforeground=INK,
                fg=MUTED, bg=SOFT, font=BODY, padx=9, pady=7, relief="flat", overrelief="flat",
                borderwidth=0, highlightthickness=1, highlightbackground=SOFT, highlightcolor=INK, cursor="hand2",
            )
            mode.grid(row=0, column=column, sticky="ew", padx=2)
            self.mode_buttons[key] = mode

        self.deck = tk.Frame(shell, bg=DECK, padx=13, pady=15)
        self.deck.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        self.talk = tk.Canvas(
            self.deck, width=84, height=76, bg=DECK, highlightcolor=LIGHT_ACCENT,
            highlightbackground=DECK, highlightthickness=2, takefocus=True,
        )
        self.talk.pack(side="left", padx=(0, 9))
        self.talk.bind("<KeyPress-space>", self.start_capture)
        self.talk.bind("<KeyRelease-space>", self.release_talk)
        signal = tk.Frame(self.deck, bg=DECK)
        signal.pack(side="right", padx=(14, 1))
        tk.Frame(self.deck, bg=DECK_EDGE, width=1).pack(side="right", fill="y", pady=2)
        mic_indicator = tk.Frame(signal, bg=DECK)
        mic_indicator.pack(anchor="w", padx=3)
        self.mic_light = tk.Canvas(mic_indicator, width=10, height=10, bg=DECK, highlightthickness=0)
        self.mic_light.pack(side="left", padx=(0, 5))
        self.mic_dot = self.mic_light.create_oval(1, 1, 9, 9, outline="")
        self.mic_label = tk.Label(mic_indicator, font=LABEL, bg=DECK, width=15, anchor="w")
        self.mic_label.pack(side="left")
        self.meter = tk.Canvas(signal, width=108, height=29, bg=DECK, highlightthickness=0)
        self.meter.pack(pady=(4, 0))
        self.meter_bars = [
            self.meter.create_line(6 + i * 9, 15 - size / 2, 6 + i * 9, 15 + size / 2,
                                   fill=DECK_EDGE, width=3, capstyle=tk.ROUND)
            for i, size in enumerate((4, 8, 13, 19, 26, 22, 17, 24, 15, 10, 6, 4))
        ]
        self.meter_level = -1
        caption = tk.Frame(self.deck, bg=DECK)
        caption.pack(side="left", fill="x", expand=True)
        self.mode_label = tk.Label(caption, font=LABEL, bg=DECK)
        self.mode_label.pack(anchor="w")
        self.talk_title = tk.Label(caption, font=DISPLAY, fg=DECK_TEXT, bg=DECK, justify="left")
        self.talk_title.pack(anchor="w")
        self.talk_hint = tk.Label(caption, font=BODY, fg=DECK_MUTED, bg=DECK, justify="left")
        self.talk_hint.pack(anchor="w", pady=(3, 0))
        caption.bind("<Configure>", self.wrap_deck_caption)
        self.capture_surface = (self.deck, self.talk, caption, self.mode_label, self.talk_title, self.talk_hint)
        for widget in self.capture_surface:
            widget.bind("<ButtonPress-1>", self.start_capture)
            widget.bind("<ButtonRelease-1>", self.release_talk)

        pane = tk.Frame(shell, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        pane.grid(row=3, column=0, sticky="nsew")
        bar = tk.Frame(pane, bg=WHITE, padx=14, pady=7)
        bar.pack(fill="x")
        tk.Label(bar, text="Conversation", bg=WHITE, fg=INK, font=("Georgia", 14, "bold")).pack(side="left")
        tk.Checkbutton(
            bar, text="Speak replies", variable=self.speak_enabled, font=BODY,
            bg=WHITE, fg=INK, activebackground=WHITE, activeforeground=INK,
            selectcolor=WHITE, highlightbackground=WHITE,
        ).pack(side="right")
        self.button(bar, "Notes & lists", self.open_notebook).pack(side="right", padx=(0, 8))
        tk.Frame(pane, bg=BORDER, height=1).pack(fill="x")
        self.reply_controls = tk.Frame(pane, bg=SOFT, padx=14, pady=6)
        self.pause_reply = self.button(self.reply_controls, "Pause", self.toggle_reply_pause)
        self.pause_reply.pack(side="left", padx=(0, 6))
        self.stop_reply = self.button(self.reply_controls, "Stop reply", lambda: self.control_reply("stop"))
        self.stop_reply.pack(side="left")
        self.thread_pane = tk.Frame(pane, bg=WHITE)
        self.thread_pane.pack(fill="both", expand=True)
        scrollbar = tk.Scrollbar(self.thread_pane)
        scrollbar.pack(side="right", fill="y")
        self.transcript = tk.Text(
            self.thread_pane, wrap="word", font=("Bahnschrift", 12), bg=WHITE, fg=INK,
            relief="flat", highlightthickness=0, padx=17, pady=16, insertbackground=INK,
            state="disabled", cursor="xterm", yscrollcommand=scrollbar.set, spacing1=2, spacing3=3,
            selectbackground=SOFT, selectforeground=INK,
        )
        self.transcript.pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=self.transcript.yview)
        self.transcript.tag_configure("YOU", font=("Consolas", 10, "bold"), foreground=MUTED, spacing1=7)
        self.transcript.tag_configure("QUACK", font=("Consolas", 10, "bold"), foreground="#296752", spacing1=7)
        self.transcript.tag_configure("NOTICE", foreground="#80502f")
        self.transcript.tag_configure("EMPTY", foreground=MUTED)
        self.transcript.tag_configure("REPLY", spacing1=3, rmargin=12)
        self.show_empty()

        composer = tk.Frame(shell, bg=PAPER)
        composer.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        self.entry = tk.Entry(
            composer, font=("Bahnschrift", 12), bg=WHITE, fg=INK, insertbackground=INK,
            relief="flat", disabledbackground=PAPER, disabledforeground=MUTED,
            highlightbackground=BORDER, highlightcolor=INK, highlightthickness=1,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=9)
        self.entry.bind("<Return>", self.send_typed)
        self.send = self.button(composer, "Send", self.send_typed, filled=True)
        self.send.pack(side="right", fill="y", padx=(8, 0))
        tk.Label(
            shell, textvariable=self.status, anchor="w", justify="left", wraplength=480,
            bg=PAPER, fg=MUTED, font=BODY,
        ).grid(row=5, column=0, sticky="ew", pady=(8, 0))

    def wrap_deck_caption(self, event):
        for label in (self.talk_title, self.talk_hint):
            label.configure(wraplength=max(100, event.width - 4))

    def button(self, parent, label, command, filled=False):
        return tk.Button(
            parent, text=label, command=command, font=BODY, padx=14, pady=5,
            fg=WHITE if filled else INK, bg=INK if filled else WHITE,
            activebackground=LIGHT_ACCENT, activeforeground=INK, relief="flat", borderwidth=0,
            highlightbackground=BORDER, highlightcolor=INK, highlightthickness=1,
            disabledforeground="#718277", cursor="hand2",
        )

    def update_controls(self):
        state = "disabled" if self.busy or self.recording else "normal"
        for widget in (self.send, self.new_chat, self.entry):
            widget.configure(state=state)
        self.settings_button.configure(state=state)
        mode = self.current_mode()
        self.selected_mode.set(mode)
        for key, widget in self.mode_buttons.items():
            available = not self.recording and (key == "manual" or self.audio_ready)
            widget.configure(state="normal" if available else "disabled",
                             foreground=DECK_TEXT if key == mode else MUTED,
                             disabledforeground=DECK_TEXT if key == mode else "#69766d")
        can_talk = mode == "manual" and self.audio_ready and not self.busy
        self.talk.configure(takefocus=can_talk)
        for widget in self.capture_surface:
            widget.configure(cursor="hand2" if can_talk else "arrow")
        playback = self.reply_playback
        if playback is not None and playback.started.is_set() and not playback.stopped.is_set() and not playback.finished.is_set():
            self.pause_reply.configure(text="Resume" if playback.paused else "Pause")
            self.reply_controls.pack(fill="x", before=self.thread_pane)
        else:
            self.reply_controls.pack_forget()
        self.update_listening_display()

    def current_mode(self):
        if self.wake_gate is not None:
            return "wake"
        return "hands-free" if self.hands_free_enabled else "manual"

    def update_listening_display(self):
        listening = self.recording or self.hands_free_listener is not None
        sleeping = self.wake_gate is not None and not self.wake_gate.awake
        if self.wake_gate is not None:
            mode_name = "WAKE MODE · ASLEEP" if sleeping else "WAKE MODE · AWAKE"
        else:
            mode_name = "HANDS-FREE" if self.hands_free_enabled else "MANUAL"

        if not self.audio_ready:
            mic, mic_color = "Mic unavailable", REST
        elif self.reply_listener is not None:
            mic, mic_color = "Mic on · reply commands", LIVE
        elif listening:
            mic, mic_color = "Mic on", LIVE
        elif self.hands_free_enabled:
            mic, mic_color = "Mic paused", PAUSED
        else:
            mic, mic_color = "Mic off", REST

        if self.busy:
            title, hint, color = self.phase or "Processing", "The microphone is off during this turn.", PAUSED
            if self.reply_listener is not None:
                hint = 'Say “continue” to resume or “stop” to end the reply.' if self.reply_playback.paused else 'Say “pause” or “stop” to control this reply.'
        elif self.settings_active and self.hands_free_enabled:
            title, hint, color = "Listening paused", "Close Settings to resume.", PAUSED
        elif self.hands_free_enabled and not listening:
            title, hint, color = "Resuming listening", "The microphone will turn back on shortly.", PAUSED
        elif sleeping:
            title, hint, color = "On standby", f'Say “{self.settings.wake_phrase}” to wake Quack.', SLEEP
        elif self.recording:
            title, color = "Recording", LIVE
            hint = "Click again to send or press Esc to cancel." if self.click_recording else "Release to send or press Esc to cancel."
        elif self.hands_free_enabled:
            title, color = "Listening", LIVE
            if self.hands_free_speaking:
                title = "Hearing you"
                hint = f"Pause for {PAUSE_SECONDS} seconds to send."
            elif self.wake_gate is not None:
                hint = f'Say “{self.settings.sleep_phrase}” on its own to sleep.'
            else:
                hint = "Speak and pause to send. Select Manual to stop listening."
        elif not self.audio_ready:
            title, hint, color = "Text chat is ready", "Set up voice input to use your microphone.", REST
        else:
            title, hint, color = "Ready to talk", "Click to start or hold to talk.", LIGHT_ACCENT

        self.mode_label.configure(text=mode_name, fg=SLEEP if sleeping else color)
        self.talk_title.configure(text=title)
        self.talk_hint.configure(text=hint)
        self.mic_label.configure(text=mic, fg=mic_color)
        self.mic_light.itemconfigure(self.mic_dot, fill=mic_color)
        self.draw_talk_icon(color, sleeping and not self.busy, self.busy)
        self.draw_meter()
        music_on = (self.settings.awake_music and self.wake_gate is not None and self.wake_gate.awake
                    and listening and not self.hands_free_speaking and not self.settings_active and not self.busy)
        self.awake_music.set_volume(self.settings.awake_music_volume if music_on else 0)

    def draw_talk_icon(self, color, sleeping, busy):
        self.talk.delete("all")
        self.talk.create_oval(8, 4, 76, 72, outline=DECK_EDGE, width=2)
        self.talk.create_oval(14, 10, 70, 66, fill=color, outline="")
        if sleeping:
            self.talk.create_oval(28, 23, 57, 53, fill=INK, outline="")
            self.talk.create_oval(37, 19, 61, 45, fill=color, outline="")
        elif busy:
            for x in (32, 42, 52):
                self.talk.create_oval(x - 2, 35, x + 3, 40, fill=INK, outline="")
        else:
            self.talk.create_line(42, 27, 42, 39, fill=INK, width=10, capstyle=tk.ROUND)
            self.talk.create_arc(30, 27, 54, 49, start=180, extent=180, style="arc", width=2, outline=INK)
            self.talk.create_line(42, 49, 42, 55, fill=INK, width=2)
            self.talk.create_line(35, 55, 49, 55, fill=INK, width=2, capstyle=tk.ROUND)

    def draw_meter(self):
        level = self.microphone.level if self.recording else 0
        if self.hands_free_listener is not None:
            level = self.hands_free_listener.microphone.level
        bars = min(len(self.meter_bars), round(level / 450))
        if bars == self.meter_level:
            return
        self.meter_level = bars
        for index, bar in enumerate(self.meter_bars):
            self.meter.itemconfigure(bar, fill=LIVE if index < bars else DECK_EDGE)

    def set_ready(self, message=None):
        self.finish_live_reply()
        self.stop_reply_listener()
        self.reply_playback = None
        self.busy = False
        self.phase = ""
        if self.hands_free_enabled and not self.settings_active and self.hands_free_listener is None and self.resume_timer is None:
            self.resume_timer = self.root.after(450, self.start_hands_free_listener)
        self.status.set(message or (
            "" if self.audio_ready else "Close Quack and rerun Start Quack.cmd to set up voice input."
        ))
        self.update_controls()

    def show_empty(self):
        self.empty = True
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.insert("end", "Start with your voice or type a message below.", "EMPTY")
        self.transcript.configure(state="disabled")

    def append(self, role, text, *, streaming=False):
        self.transcript.configure(state="normal")
        if self.empty:
            self.transcript.delete("1.0", "end")
            self.empty = False
        if role != "NOTICE":
            self.transcript.insert("end", role + "\n", role)
        tag = "NOTICE" if role == "NOTICE" else "REPLY"
        if streaming:
            self.transcript.mark_set("reply_start", "end-1c")
            self.transcript.mark_gravity("reply_start", "left")
        self.transcript.insert("end", text, tag)
        if streaming:
            self.transcript.mark_set("reply_end", "end-1c")
            self.transcript.mark_gravity("reply_end", "left")
            self.live_reply = True
        self.transcript.insert("end", "\n\n", tag)
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def show_reply(self, text, *, final=False):
        if not self.live_reply:
            self.append("QUACK", text, streaming=not final)
        else:
            transcript = self.transcript
            follow_tail = transcript.yview()[1] >= 0.999
            previous = transcript.get("reply_start", "reply_end")
            if text != previous:
                transcript.configure(state="normal")
                transcript.mark_gravity("reply_end", "right")
                if text.startswith(previous):
                    transcript.insert("reply_end", text[len(previous):], "REPLY")
                else:
                    transcript.delete("reply_start", "reply_end")
                    transcript.insert("reply_end", text, "REPLY")
                transcript.mark_gravity("reply_end", "left")
                transcript.configure(state="disabled")
                if follow_tail:
                    transcript.see("end")
        if final:
            self.last_reply = text
            self.finish_live_reply()

    def finish_live_reply(self):
        if self.live_reply:
            self.transcript.mark_unset("reply_start", "reply_end")
            self.live_reply = False

    def clear_chat(self):
        self.stop_hands_free_listener()
        self.chat.clear()
        self.keep_chat()
        self.notebook.confirmation.forget()
        self.last_reply = ""
        self.finish_live_reply()
        self.show_empty()
        self.set_ready()

    def open_notebook(self):
        if self.notebook_window is None or not self.notebook_window.window.winfo_exists():
            self.notebook_window = NotebookWindow(self)
        self.notebook_window.refresh()
        self.notebook_window.window.lift()

    def watch_reminders(self):
        previous = []
        planner = self.notebook.planner
        while not self.closed.is_set():
            planner.reminders_changed.clear()
            try:
                now = time.time()
                due = planner.reminders(through=now)
                upcoming = planner.next_reminder_time(now)
            except (OSError, sqlite3.Error):
                # A temporarily unavailable notebook can be retried without acknowledging any reminders.
                self.closed.wait(5)
                continue
            if due != previous:
                self.events.put(("reminders_due", due))
                previous = due
            delay = MAX_REMINDER_WAIT if upcoming is None else upcoming - time.time()
            if not self.closed.is_set():
                planner.reminders_changed.wait(min(MAX_REMINDER_WAIT, max(0.2, delay)))

    def show_due_reminders(self, reminders):
        previous = {reminder.id for reminder in self.reminder_alert.reminders} if self.reminder_alert else set()
        for reminder in reminders:
            if reminder.id not in previous:
                self.append("NOTICE", f"Reminder · {reminder.body}")
                if self.settings.windows_notifications and self.shell is not None:
                    self.shell.notify_user("Quack reminder", reminder.body)
        if reminders:
            if self.reminder_alert is None:
                self.reminder_alert = ReminderAlert(self.root, self.dismiss_reminders, self.snooze_reminders)
            self.reminder_alert.show(reminders)
        elif self.reminder_alert is not None:
            self.reminder_alert.window.destroy()
            self.reminder_alert = None
        if self.notebook_window is not None and self.notebook_window.window.winfo_exists():
            self.notebook_window.refresh()

    def snooze_reminders(self, seconds):
        alert = self.reminder_alert
        if alert is None:
            return
        try:
            self.notebook.planner.snooze_reminders([reminder.id for reminder in alert.reminders], seconds)
        except (OSError, sqlite3.Error):
            messagebox.showerror("Reminder", "Quack couldn’t snooze the reminders. Try again.", parent=alert.window)
            return
        self.show_due_reminders([])

    def dismiss_reminders(self):
        alert = self.reminder_alert
        if alert is None:
            return
        try:
            self.notebook.planner.dismiss_reminders(reminder.id for reminder in alert.reminders)
        except (OSError, sqlite3.Error):
            messagebox.showerror("Reminder", "Quack couldn’t dismiss the reminders. Try again.", parent=alert.window)
            return
        self.show_due_reminders([])

    def open_preferences(self):
        if self.busy or self.recording:
            return
        self.settings_active = True
        self.stop_hands_free_listener()
        self.speech.close()
        self.update_controls()
        if self.preferences is None:
            self.preferences = Preferences(self)
        else:
            self.preferences.show()

    def restore_chat(self):
        if not self.settings.remember_chat:
            return
        self.chat.history = load_history()
        for message in self.chat.history:
            if message["role"] == "user":
                self.append("YOU", message["content"])
            else:
                self.append("QUACK", message["content"])
                self.last_reply = message["content"]
        if self.chat.history:
            self.append("NOTICE", "Restored your last conversation. Select New chat to start fresh.")

    def keep_chat(self):
        """Save the conversation if the setting asks for it, otherwise make sure none is on disk."""
        try:
            save_history(self.chat.history if self.settings.remember_chat else [])
        except OSError as error:
            quack_log.log_error("saving conversation", error)

    def start_desktop_shell(self):
        """Create the tray icon and hotkey that the current settings ask for."""
        if self.shell is not None:
            self.shell.close()
            self.shell = None
        settings = self.settings
        hotkey = settings.push_to_talk_hotkey if settings.push_to_talk_hotkey_enabled else None
        icon = settings.keep_in_tray or settings.windows_notifications
        if not (icon or hotkey):
            return
        try:
            self.shell = DesktopShell(lambda name: self.events.put(("shell", name)), icon=icon, hotkey=hotkey)
        except (ValueError, OSError) as error:
            quack_log.log_error("desktop shell", error)
            self.append("NOTICE", f"Could not set up the tray or hotkey. {error}")

    def update_sign_in_entry(self):
        try:
            set_start_with_windows(self.settings.start_with_windows)
        except OSError as error:
            quack_log.log_error("start with Windows", error)
            self.append("NOTICE", "Could not change whether Quack starts when you sign in.")

    def handle_shell_event(self, name):
        if name == "show":
            self.show_window()
        elif name == "hotkey":
            self.hotkey_pressed()
        elif name == "icon_failed":
            self.append("NOTICE", "Windows did not accept the Quack tray icon.")
        elif name == "hotkey_failed":
            self.append("NOTICE", f"{self.settings.push_to_talk_hotkey} is in use by another program. Choose another hotkey.")

    def hotkey_pressed(self):
        """Press once to talk and again to send, from any program."""
        self.show_window()  # The window shows that the microphone is on.
        if self.recording:
            self.stop_capture()
        elif not (self.busy or self.hands_free_enabled or self.settings_active) and self.audio_ready:
            if self.open_microphone():
                self.click_recording = True
                self.update_controls()

    def close_window(self):
        if self.settings.keep_in_tray and self.shell is not None and self.shell.has_icon:
            self.hide_to_tray()
        else:
            self.close()

    def hide_to_tray(self):
        # The microphone is never left on while there is no window to show it.
        if self.recording:
            self.release_capture()
            self.microphone.close()
            self.set_ready()
        if self.hands_free_enabled:
            self.stop_automatic()
        self.stop_reply_listener()
        self.root.withdraw()
        if not self.busy and not self.settings_active:
            # Let go of the speech models while idle. They load again when next used.
            self.release_models()
            self.speech.close()
            self.speech = Speech(self.settings, on_notice=lambda note: self.events.put(("NOTICE", note)))
        if not self.told_about_tray:
            self.told_about_tray = True
            self.shell.notify_user("Quack is still running", "Reminders will still appear. Right-click the duck to quit.")

    def apply_settings(self, settings):
        previous = self.settings
        save_settings(settings)
        self.speech.close()
        changed = (settings.chat_model, settings.compressed_voice_selected) != (
            previous.chat_model, previous.compressed_voice_selected)
        if changed and previous.compressed_voice_selected:
            threading.Thread(target=self.chat.unload, args=(previous.chat_model,), daemon=True).start()
        self.settings = settings
        quack_log.enabled = settings.setup_write_log
        self.notebook.planner.default_time = settings.default_reminder_time
        self.speech = Speech(settings, on_notice=lambda note: self.events.put(("NOTICE", note)))
        self.chat.model = settings.chat_model
        self.place_chat_model()
        self.model_label.configure(text=settings.chat_model)
        self.audio_ready = transcription_ready(settings)
        self.voice_ready = playback_ready(settings)
        desktop = ("keep_in_tray", "windows_notifications", "push_to_talk_hotkey_enabled", "push_to_talk_hotkey")
        if any(getattr(settings, name) != getattr(previous, name) for name in desktop):
            self.start_desktop_shell()
        if settings.start_with_windows != previous.start_with_windows:
            self.update_sign_in_entry()
        if settings.remember_chat != previous.remember_chat:
            self.keep_chat()
        if self.wake_gate is not None and (settings.wake_phrase, settings.sleep_phrase) != (previous.wake_phrase, previous.sleep_phrase):
            self.wake_gate = WakeGate(settings.wake_phrase, settings.sleep_phrase)

    def choose_mode(self):
        mode = self.selected_mode.get()
        if mode == self.current_mode():
            return
        if mode == "manual":
            self.stop_automatic()
            return
        if self.audio_ready and not self.recording:
            self.stop_hands_free_listener()
            try:
                self.wake_gate = WakeGate(self.settings.wake_phrase, self.settings.sleep_phrase) if mode == "wake" else None
            except ValueError as error:
                self.stop_automatic(str(error))
                return
            self.hands_free_enabled = True
            if self.wake_gate is None:
                self.warm_up()
            if not self.busy:
                self.start_hands_free_listener()
        self.update_controls()

    def stop_automatic(self, message="Automatic listening stopped."):
        self.hands_free_enabled = False
        self.wake_gate = None
        self.stop_hands_free_listener()
        if not self.busy:
            self.status.set(message)
        self.update_controls()

    def start_hands_free_listener(self):
        self.resume_timer = None
        if not self.hands_free_enabled or self.settings_active or self.busy or self.hands_free_listener is not None:
            return
        listener = HandsFreeListener(self.events.put)
        try:
            listener.start()
        except Exception as error:
            quack_log.log_error("hands-free microphone", error)
            self.hands_free_enabled = False
            self.wake_gate = None
            self.set_ready("Could not open the default microphone. Check Windows sound and microphone permissions.")
            return
        self.hands_free_listener = listener
        self.status.set("")
        self.update_controls()

    def stop_hands_free_listener(self):
        self.awake_music.set_volume(0)
        if self.resume_timer is not None:
            self.root.after_cancel(self.resume_timer)
            self.resume_timer = None
        if self.hands_free_listener is not None:
            listener, self.hands_free_listener = self.hands_free_listener, None
            try:
                listener.close()
            except Exception as error:
                self.append("NOTICE", f"Could not close the microphone cleanly. {error}")
        self.hands_free_speaking = False

    def start_capture(self, event):
        pointer = event.type == tk.EventType.ButtonPress
        if self.busy or self.hands_free_enabled or not self.audio_ready:
            return "break"
        if self.recording:
            if self.click_recording and pointer:
                self.stop_capture()
            return "break"
        self.press_event_time = event.time
        if self.open_microphone() and pointer:
            try:
                self.deck.grab_set()
            except tk.TclError:
                pass
        return "break"

    def open_microphone(self):
        """Start a push-to-talk recording. Return False if the microphone could not open."""
        self.talk.focus_set()
        try:
            self.microphone.start()
        except Exception as error:
            quack_log.log_error("push-to-talk microphone", error)
            self.set_ready("Could not open the default microphone. Check Windows sound and microphone permissions.")
            return False
        self.recording = True
        self.click_recording = False
        self.status.set("")
        self.capture_timer = self.root.after(30_000, self.stop_capture)
        self.update_controls()
        return True

    def release_talk(self, event):
        if not self.recording or self.click_recording:
            return "break"
        if event.type == tk.EventType.ButtonRelease and (event.time - self.press_event_time) % (2**32) < 350:
            if self.deck.grab_current() == self.deck:
                self.deck.grab_release()
            self.click_recording = True
            self.update_controls()
            return "break"
        return self.stop_capture()

    def release_capture(self):
        self.recording = False
        self.click_recording = False
        if self.deck.grab_current() == self.deck:
            self.deck.grab_release()
        if self.capture_timer is not None:
            self.root.after_cancel(self.capture_timer)
            self.capture_timer = None

    def stop_capture(self, _event=None):
        if not self.recording:
            return "break"
        self.release_capture()
        try:
            audio = self.microphone.finish()
        except Exception as error:
            quack_log.log_error("recording", error)
            self.set_ready("Could not read the microphone recording. Try again.")
            return "break"
        if audio is None:
            self.set_ready("The recording was too short. Speak before you send.")
        elif self.microphone.peak < 80:
            self.set_ready("No microphone signal. Check the mic mute switch and Windows input level.")
        else:
            self.start_turn(audio=audio)
        return "break"

    def cancel_capture(self, _event=None):
        if self.control_reply("stop"):
            return "break"
        if self.hands_free_enabled:
            self.stop_automatic()
        elif self.recording:
            self.release_capture()
            try:
                self.microphone.close()
            finally:
                self.set_ready("Recording canceled.")

    def send_typed(self, _event=None):
        if self.busy or self.recording:
            return "break"
        text = self.entry.get().strip()
        if text:
            self.entry.delete(0, "end")
            self.start_turn(text=text)
        return "break"

    def start_turn(self, *, text=None, audio=None, wake_gate=None, dictated=False, timer=None):
        self.busy = True
        self.stop_hands_free_listener()
        playback = None
        if wake_gate is None and self.voice_ready and self.speak_enabled.get():
            echo_sample_rate = SAMPLE_RATE if self.settings.reply_echo_filter else None
            playback = ReplyPlayback(echo_sample_rate=echo_sample_rate, volume=self.settings.reply_volume)
        timer = timer or quack_timing.ReplyTimer()
        if playback is not None:
            playback.timer = timer
        self.reply_playback = playback
        self.phase = ("Checking wake phrase" if wake_gate is not None and not wake_gate.awake
                      else "Transcribing" if audio is not None else "Reading message")
        self.status.set("")
        self.update_controls()
        threading.Thread(target=self.run_turn, args=(text, audio, playback, wake_gate),
                         kwargs={"dictated": dictated, "timer": timer}, daemon=True).start()

    def run_turn(self, text, audio, playback, wake_gate=None, *, dictated=False, timer=None):
        try:
            if audio is not None:
                hotwords = None
                if wake_gate is not None:
                    if wake_gate.awake:
                        hotwords = self.settings.sleep_phrase
                    elif not self.settings.strict_wake_detection:
                        hotwords = self.settings.wake_phrase
                text = self.speech.transcribe(audio, hotwords=hotwords)
                if timer is not None:
                    timer.transcribed()
                if wake_gate is not None:
                    self.events.put(("wake_text", (wake_gate, text, timer)))
                    return
                if not text:
                    self.events.put(("ready", "No speech detected. Watch the input bars while speaking and try again."))
                    return
            if self.closed.is_set():
                return
            self.events.put(("YOU", text))
            if playback is not None and self.settings.automatic_expression and wants_slower_repeat(text):
                if self.last_reply:
                    self.events.put(("NOTICE", "Repeating the previous reply more slowly."))
                    self.play_reply(split_sentences(self.last_reply), playback, slower=True)
                else:
                    answer = "There's no reply to repeat yet."
                    self.events.put(("QUACK", answer))
                    self.play_reply((answer,), playback)
            else:
                prepare_note = None
                if (dictated or audio is not None) and self.settings.polish_dictated_notes:
                    prepare_note = self.prepare_dictated_note
                answer = clock_reply(text)
                if answer is not None:
                    self.notebook.confirmation.forget()
                else:
                    split_items = self.chat.split_items if self.settings.split_list_items_with_model else None
                    answer = self.notebook.reply(
                        text, suggest_topic=self.suggest_note_topic, prepare_note=prepare_note, split_items=split_items,
                    )
                if answer is None:
                    self.events.put(("phase", "Thinking"))
                    self.reply_to_chat(text, playback)
                else:
                    self.events.put(("notebook_reply", answer))
                    if playback is not None:
                        # Qwen takes a long time over a whole list, so it gets one line or sentence at a time.
                        sentences = (answer,) if self.settings.speech_engine == PIPER_ENGINE else speech_pieces(answer)
                        self.play_reply(sentences, playback, context=text)
        except Exception as error:
            quack_log.log_error("turn", error)
            self.events.put(("NOTICE", str(error)))
            self.events.put(("ready", "Try again or type a message."))
            return
        finally:
            if playback is not None:
                playback.finish()
        stopped = playback is not None and playback.stopped.is_set()
        if playback is not None:
            self.record_timing(playback)
        self.events.put(("ready", "Reply stopped. Ask again when you’re ready." if stopped else None))

    def record_timing(self, playback):
        timer = playback.timer
        record = timer.record() if timer is not None else None
        if record is None:
            return
        if quack_log.enabled:
            settings = self.settings
            quack_timing.save(record, {
                "source": "chat" if timer.from_model else "local",
                "model": settings.chat_model, "chat_on_cpu": self.chat.cpu_only,
                "voice": settings.speech_engine,
                "voice_device": "CPU" if settings.speech_engine == PIPER_ENGINE else settings.qwen_device,
                "compressed": self.speech.streaming,
                "accelerated": (not self.speech.streaming and settings.qwen_cuda_voice
                                and settings.accelerated_qwen_cuda),
                "ahead": self.speech.streaming or (settings.qwen_cuda_voice and settings.buffer_qwen_sentences),
                "interrupted": playback.interrupted,
            })
        if self.settings.show_reply_timing:
            self.events.put(("NOTICE", quack_timing.summary(record)))

    def reply_to_chat(self, text, playback):
        self.place_chat_model()
        on_text = None
        if self.settings.live_reply_text:
            on_text = lambda reply: self.events.put(("reply_text", reply))
        entries = self.notebook_entries(text)
        if playback is None:
            self.events.put(("QUACK", self.chat.reply(text, on_text=on_text, entries=entries)))
            return
        sentences = queue.Queue()
        history = self.chat.history[:]
        speaker = threading.Thread(
            target=self.play_reply, args=(playback.queued_sentences(sentences), playback),
            kwargs={"prepare": True, "context": text}, daemon=True,
        )
        speaker.start()
        timer = playback.timer

        def sentence_written(sentence):
            if timer is not None:
                timer.text_ready(sentence)
            sentences.put(sentence)

        try:
            answer = self.chat.reply(
                text, on_sentence=sentence_written, on_text=on_text, cancelled=playback.stopped, entries=entries,
            )
            if timer is not None:
                timer.from_model = True
                timer.generation = self.chat.last_stats
            if answer is not None and not playback.stopped.is_set():
                self.events.put(("QUACK", answer))
        finally:
            sentences.put(None)
            speaker.join()
            playback.finish()
            if playback.stopped.is_set():
                self.chat.history = history

    def notebook_entries(self, question):
        if not self.settings.chat_reads_notebook:
            return []
        try:
            entries = relevant_entries(self.notebook, question)
        except (OSError, sqlite3.Error) as error:
            quack_log.log_error("notebook lookup", error)
            return []
        if entries:
            # Shown so an answer can be checked against what was actually saved.
            self.events.put(("NOTICE", "From your notebook:\n" + "\n".join(entries)))
        return entries

    def play_reply(self, sentences, playback, *, prepare=False, context="", slower=False):
        try:
            if prepare and not self.closed.is_set():
                self.speech.prepare_playback()
            # A streamed sentence plays as it is generated, so the next one is always prepared ahead.
            buffered = self.speech.streaming or (self.settings.qwen_cuda_voice and self.settings.buffer_qwen_sentences)
            chunks = self.synthesize_sentences(sentences, playback, context, slower)
            with closing(prefetch_sentences(chunks) if buffered else chunks) as audio:
                try:
                    for index, (sentence, wav) in enumerate(audio):
                        if self.closed.is_set() or not playback.wait_to_play():
                            return
                        if not playback.started.is_set():
                            playback.started.set()
                            self.events.put(("reply_started", playback))
                        timer = playback.timer
                        if timer is None:
                            playback.play(wav, sentence)
                            continue
                        playback.play(wav, sentence, on_start=lambda number=index: timer.playing(number))
                        timer.played(index)
                        if not isinstance(wav, bytes):
                            timer.streamed(index, wav.seconds, wav.generate)
                finally:
                    if buffered:
                        playback.cancel_synthesis()
        except Exception as error:
            if not playback.stopped.is_set():
                quack_log.log_error("speech playback", error)
                self.events.put(("NOTICE", f"Could not play the reply. {error}"))
        finally:
            self.speech.cancel_pending()  # Nothing more of this reply will be heard.

    def synthesize_sentences(self, sentences, playback, context, slower):
        previous = ""
        cancelled = playback.synthesis_cancelled
        timer = playback.timer
        for index, sentence in enumerate(sentences):
            if self.closed.is_set() or not playback.wait_to_play():
                return
            if not previous:
                self.events.put(("phase", "Preparing speech"))
            if timer is not None:
                timer.synthesis_started(index, sentence)
            wav = self.speech.synthesize(
                sentence, context=context, previous=previous, slower=slower, cancelled=cancelled,
            )
            if wav is None or self.closed.is_set() or playback.stopped.is_set():
                return
            if timer is not None:
                if isinstance(wav, bytes):
                    timer.synthesized(index, wav, self.speech.last_voice_timing)
                else:
                    timer.first_audio(index, self.speech.last_voice_timing.get("load", 0.0))
            previous = sentence
            yield sentence, wav

    def toggle_reply_pause(self):
        playback = self.reply_playback
        if playback is not None:
            self.control_reply("resume" if playback.paused else "pause")

    def control_reply(self, action):
        playback = self.reply_playback
        if playback is None or not playback.started.is_set() or not playback.command(action):
            return False
        self.apply_reply_action(playback, action)
        return True

    def apply_reply_action(self, playback, action):
        if playback is not self.reply_playback:
            return
        if action == "stop":
            self.stop_reply_listener()
            self.phase = "Stopping reply"
        else:
            self.phase = "Reply paused" if playback.paused else "Speaking"
        self.update_controls()

    def start_reply_listener(self, playback):
        if playback is not self.reply_playback or playback.finished.is_set() or playback.stopped.is_set():
            return
        self.phase = "Reply paused" if playback.paused else "Speaking"
        if self.audio_ready and not (self.settings.keep_in_tray and self.root.state() == "withdrawn"):
            echo = playback.echo_filter
            listener = HandsFreeListener(lambda event: self.hear_reply_command(playback, event), command_only=True,
                                         filter_audio=echo.filter_mic if echo is not None else None)
            try:
                listener.start()
            except Exception as error:
                quack_log.log_error("reply commands microphone", error)
                self.status.set(f"Voice reply controls are unavailable. {error}")
            else:
                self.reply_listener = listener
        self.update_controls()

    def hear_reply_command(self, playback, event):
        name, (_, value) = event
        if playback.finished.is_set() or playback.stopped.is_set() or self.closed.is_set():
            return
        if name == "hands_free_error":
            self.events.put(("reply_mic_error", (playback, value)))
        elif name in {"hands_free_turn", "hands_free_command_window"}:
            mixed = name == "hands_free_command_window"
            hints = "stop, pause, continue, resume" if playback.echo_filter is not None and not mixed else None
            text = self.speech.transcribe(value, hotwords=hints)
            command = playback.heard_command(text, mixed=mixed)
            if command and playback.command(command):
                self.events.put(("reply_action", (playback, command)))

    def stop_reply_listener(self):
        if self.reply_listener is not None:
            listener, self.reply_listener = self.reply_listener, None
            try:
                listener.close()
            except Exception as error:
                if not self.closed.is_set():
                    self.append("NOTICE", f"Could not close the reply command microphone. {error}")

    def suggest_note_topic(self, body, topics):
        self.events.put(("phase", "Choosing note topic"))
        return self.chat.suggest_note_topic(body, topics)

    def prepare_dictated_note(self, body, topics):
        self.events.put(("phase", "Preparing note"))
        return self.chat.prepare_note(body, topics)

    def handle_wake_text(self, gate, text, timer=None):
        if gate is not self.wake_gate or not text:
            self.set_ready()
            return
        was_awake = gate.awake
        _, message = gate.hear(text)
        if gate.awake != was_awake:
            if gate.awake:
                self.warm_up()
            else:
                self.release_models()
            self.busy = True
            self.stop_hands_free_listener()
            self.phase = "Waking" if gate.awake else "Going to sleep"
            self.status.set("")
            self.update_controls()
            threading.Thread(target=self.play_wake_feedback, args=(gate, gate.awake, message, timer), daemon=True).start()
        elif message:
            self.start_turn(text=message, dictated=True, timer=timer)
        else:
            self.set_ready()

    def play_wake_feedback(self, gate, awake, message, timer=None):
        error = None
        try:
            if not self.closed.is_set():
                play_wake_cue(awake)
        except (ImportError, OSError, RuntimeError) as problem:
            error = str(problem)
        self.events.put(("wake_feedback", (gate, message, error, timer)))

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def poll(self):
        self.poll_timer = None
        if self.instance is not None and self.instance.show_requested():
            self.show_window()
        if self.recording or self.hands_free_listener is not None:
            self.draw_meter()
        while True:
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "phase":
                self.phase = value
                self.update_listening_display()
            elif event == "ready":
                if self.settings.remember_chat:
                    self.keep_chat()
                self.set_ready(value)
            elif event == "wake_text":
                self.handle_wake_text(*value)
            elif event == "wake_feedback":
                gate, message, error, timer = value
                if error:
                    self.append("NOTICE", f"Could not play the wake-mode chime. {error}")
                if gate is self.wake_gate and message:
                    self.start_turn(text=message, dictated=True, timer=timer)
                else:
                    self.set_ready()
            elif event == "shell":
                if value == "quit":
                    self.close()
                    return
                self.handle_shell_event(value)
            elif event == "music_error":
                self.status.set(f"Could not play awake music. {value}")
            elif event == "reply_started":
                self.start_reply_listener(value)
            elif event == "reply_action":
                self.apply_reply_action(*value)
            elif event == "reply_mic_error":
                playback, error = value
                if playback is self.reply_playback:
                    self.stop_reply_listener()
                    self.status.set(f"Voice reply controls are unavailable. {error}")
                    self.update_controls()
            elif event == "reply_text":
                self.show_reply(value)
            elif event == "QUACK":
                self.show_reply(value, final=True)
            elif event == "notebook_reply":
                self.show_reply(value, final=True)
                if self.notebook_window is not None and self.notebook_window.window.winfo_exists():
                    self.notebook_window.refresh()
            elif event == "reminders_due":
                try:
                    due = self.notebook.planner.reminders(through=time.time())
                except (OSError, sqlite3.Error):
                    due = value
                self.show_due_reminders(due)
            elif event.startswith("hands_free_"):
                listener, result = value
                if listener is not self.hands_free_listener:
                    continue
                if event == "hands_free_turn":
                    timer = quack_timing.ReplyTimer(pause=PAUSE_SECONDS)
                    self.start_turn(audio=result, wake_gate=self.wake_gate, timer=timer)
                elif event == "hands_free_speech":
                    self.hands_free_speaking = True
                    self.update_controls()
                else:
                    self.stop_automatic()
                    self.append("NOTICE", result)
                    self.status.set("Automatic listening stopped. You can still use Manual mode.")
            else:
                self.append(event, value)
        if not self.closed.is_set():
            active = self.busy or self.recording or self.hands_free_listener is not None
            self.poll_timer = self.root.after(BUSY_POLL_MS if active else IDLE_POLL_MS, self.poll)

    def close(self):
        self.closed.set()
        if self.shell is not None:
            self.shell.close()
            self.shell = None
        self.notebook.planner.reminders_changed.set()
        if self.poll_timer is not None:
            self.root.after_cancel(self.poll_timer)
            self.poll_timer = None
        if self.reply_playback is not None:
            self.reply_playback.command("stop")
        self.stop_reply_listener()
        self.awake_music.close()
        try:
            self.stop_hands_free_listener()
        finally:
            try:
                self.microphone.close()
            finally:
                try:
                    self.speech.close()
                finally:
                    if self.settings.compressed_voice_selected:
                        self.chat.unload()  # Otherwise it would hold the GPU for the rest of the hour.
                    self.chat.close()
                    self.root.destroy()


def main():
    # pythonw has no console streams, but download libraries write progress to them.
    if sys.stdout is None or sys.stderr is None:
        fallback = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = fallback
        if sys.stderr is None:
            sys.stderr = fallback

    instance = SingleInstance()
    if not instance.first:
        instance.ask_to_show()
        return
    root = tk.Tk()
    quack_log.catch_unhandled(root)
    app = Quack(root, instance)
    if "--background" in sys.argv:  # Started at sign-in.
        if app.settings.keep_in_tray and app.shell is not None and app.shell.has_icon:
            root.withdraw()
        else:
            root.iconify()
    root.mainloop()


if __name__ == "__main__":
    main()
