import os
import queue
import sqlite3
import sys
import threading
import time
import tkinter as tk
from contextlib import closing
from tkinter import font, messagebox, simpledialog

from quack_audio import Microphone, Speech, playback_ready, transcription_ready
from quack_chat import OllamaChat, split_sentences
from quack_config import load_settings, save_settings
from quack_expression import wants_slower_repeat
from quack_feedback import AwakeMusic, play_wake_cue
from quack_hands_free import PAUSE_SECONDS, SAMPLE_RATE, HandsFreeListener
from quack_notebook import Notebook
from quack_planner import format_when, parse_when
from quack_playback import ReplyPlayback, prefetch_sentences
from quack_preferences import Preferences
from quack_theme import (
    BODY, BORDER, DECK, DECK_EDGE, DECK_MUTED, DECK_TEXT, DISPLAY, INK,
    LABEL, LIGHT_ACCENT, LIVE, MUTED, PAPER, PAUSED, REST, SLEEP, SOFT, WHITE,
)
from quack_wake import WakeGate


class Quack:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.chat = OllamaChat(
            self.settings.chat_model, cpu_only=self.settings.qwen_cuda_voice and self.settings.cpu_chat_for_qwen_cuda,
        )
        self.notebook = Notebook()
        self.notebook_window = None
        self.reminder_alert = None
        self.microphone = Microphone()
        self.speech = Speech(self.settings, on_notice=lambda note: self.events.put(("NOTICE", note)))
        self.events = queue.Queue()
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
        self.build()
        self.set_ready()
        self.poll_timer = self.root.after(40, self.poll)
        threading.Thread(target=self.watch_reminders, daemon=True).start()

    def build(self):
        root = self.root
        root.title("Quack")
        root.geometry("750x720")
        root.minsize(540, 590)
        root.configure(background=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)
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
        while not self.closed.is_set():
            try:
                due = self.notebook.planner.reminders(through=time.time())
            except (OSError, sqlite3.Error):
                # A temporarily unavailable notebook can be retried without acknowledging any reminders.
                self.closed.wait(5)
                continue
            if due != previous:
                self.events.put(("reminders_due", due))
                previous = due
            self.closed.wait(1)

    def show_due_reminders(self, reminders):
        previous = {reminder.id for reminder in self.reminder_alert.reminders} if self.reminder_alert else set()
        for reminder in reminders:
            if reminder.id not in previous:
                self.append("NOTICE", f"Reminder · {reminder.body}")
        if reminders:
            if self.reminder_alert is None:
                self.reminder_alert = ReminderAlert(self.root, self.dismiss_reminders)
            self.reminder_alert.show(reminders)
        elif self.reminder_alert is not None:
            self.reminder_alert.window.destroy()
            self.reminder_alert = None
        if self.notebook_window is not None and self.notebook_window.window.winfo_exists():
            self.notebook_window.refresh()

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

    def apply_settings(self, settings):
        previous = self.settings
        save_settings(settings)
        self.speech.close()
        self.settings = settings
        self.speech = Speech(settings, on_notice=lambda note: self.events.put(("NOTICE", note)))
        self.chat.model = settings.chat_model
        self.chat.cpu_only = settings.qwen_cuda_voice and settings.cpu_chat_for_qwen_cuda
        self.model_label.configure(text=settings.chat_model)
        self.audio_ready = transcription_ready(settings)
        self.voice_ready = playback_ready(settings)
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
        except Exception:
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
        self.talk.focus_set()
        try:
            self.microphone.start()
        except Exception:
            self.set_ready("Could not open the default microphone. Check Windows sound and microphone permissions.")
            return "break"
        if pointer:
            try:
                self.deck.grab_set()
            except tk.TclError:
                pass
        self.recording = True
        self.click_recording = False
        self.status.set("")
        self.capture_timer = self.root.after(30_000, self.stop_capture)
        self.update_controls()
        return "break"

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
        except Exception:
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

    def start_turn(self, *, text=None, audio=None, wake_gate=None, dictated=False):
        self.busy = True
        self.stop_hands_free_listener()
        playback = None
        if wake_gate is None and self.voice_ready and self.speak_enabled.get():
            echo_sample_rate = SAMPLE_RATE if self.settings.reply_echo_filter else None
            playback = ReplyPlayback(echo_sample_rate=echo_sample_rate, volume=self.settings.reply_volume)
        self.reply_playback = playback
        self.phase = ("Checking wake phrase" if wake_gate is not None and not wake_gate.awake
                      else "Transcribing" if audio is not None else "Reading message")
        self.status.set("")
        self.update_controls()
        threading.Thread(target=self.run_turn, args=(text, audio, playback, wake_gate),
                         kwargs={"dictated": dictated}, daemon=True).start()

    def run_turn(self, text, audio, playback, wake_gate=None, *, dictated=False):
        try:
            if audio is not None:
                hotwords = None
                if wake_gate is not None:
                    if wake_gate.awake:
                        hotwords = self.settings.sleep_phrase
                    elif not self.settings.strict_wake_detection:
                        hotwords = self.settings.wake_phrase
                text = self.speech.transcribe(audio, hotwords=hotwords)
                if wake_gate is not None:
                    self.events.put(("wake_text", (wake_gate, text)))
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
                answer = self.notebook.reply(text, suggest_topic=self.suggest_note_topic, prepare_note=prepare_note)
                if answer is None:
                    self.events.put(("phase", "Thinking"))
                    self.reply_to_chat(text, playback)
                else:
                    self.events.put(("notebook_reply", answer))
                    if playback is not None:
                        sentences = split_sentences(answer) if self.settings.automatic_expression else (answer,)
                        self.play_reply(sentences, playback, context=text)
        except Exception as error:
            self.events.put(("NOTICE", str(error)))
            self.events.put(("ready", "Try again or type a message."))
            return
        finally:
            if playback is not None:
                playback.finish()
        stopped = playback is not None and playback.stopped.is_set()
        self.events.put(("ready", "Reply stopped. Ask again when you’re ready." if stopped else None))

    def reply_to_chat(self, text, playback):
        on_text = None
        if self.settings.live_reply_text:
            on_text = lambda reply: self.events.put(("reply_text", reply))
        if playback is None:
            self.events.put(("QUACK", self.chat.reply(text, on_text=on_text)))
            return
        sentences = queue.Queue()
        history = self.chat.history[:]
        speaker = threading.Thread(
            target=self.play_reply, args=(playback.queued_sentences(sentences), playback),
            kwargs={"prepare": True, "context": text}, daemon=True,
        )
        speaker.start()
        try:
            answer = self.chat.reply(text, on_sentence=sentences.put, on_text=on_text, cancelled=playback.stopped)
            if answer is not None and not playback.stopped.is_set():
                self.events.put(("QUACK", answer))
        finally:
            sentences.put(None)
            speaker.join()
            playback.finish()
            if playback.stopped.is_set():
                self.chat.history = history

    def play_reply(self, sentences, playback, *, prepare=False, context="", slower=False):
        try:
            if prepare and not self.closed.is_set():
                self.speech.prepare_playback()
            buffered = self.settings.qwen_cuda_voice and self.settings.buffer_qwen_sentences
            chunks = self.synthesize_sentences(sentences, playback, context, slower, buffered)
            with closing(prefetch_sentences(chunks) if buffered else chunks) as audio:
                try:
                    for sentence, wav in audio:
                        if self.closed.is_set() or not playback.wait_to_play():
                            return
                        if not playback.started.is_set():
                            playback.started.set()
                            self.events.put(("reply_started", playback))
                        playback.play(wav, sentence)
                finally:
                    if buffered:
                        playback.cancel_synthesis()
        except Exception as error:
            if not playback.stopped.is_set():
                self.events.put(("NOTICE", f"Could not play the reply. {error}"))

    def synthesize_sentences(self, sentences, playback, context, slower, buffered):
        previous = ""
        cancelled = playback.synthesis_cancelled if buffered else None
        for sentence in sentences:
            if self.closed.is_set() or not playback.wait_to_play():
                return
            if not previous:
                self.events.put(("phase", "Preparing speech"))
            wav = self.speech.to_wav(sentence, context=context, previous=previous, slower=slower, cancelled=cancelled)
            if wav is None or self.closed.is_set() or playback.stopped.is_set():
                return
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
        if self.audio_ready:
            echo = playback.echo_filter
            listener = HandsFreeListener(lambda event: self.hear_reply_command(playback, event), command_only=True,
                                         filter_audio=echo.filter_mic if echo is not None else None)
            try:
                listener.start()
            except Exception as error:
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

    def handle_wake_text(self, gate, text):
        if gate is not self.wake_gate or not text:
            self.set_ready()
            return
        was_awake = gate.awake
        _, message = gate.hear(text)
        if gate.awake != was_awake:
            self.busy = True
            self.stop_hands_free_listener()
            self.phase = "Waking" if gate.awake else "Going to sleep"
            self.status.set("")
            self.update_controls()
            threading.Thread(target=self.play_wake_feedback, args=(gate, gate.awake, message), daemon=True).start()
        elif message:
            self.start_turn(text=message, dictated=True)
        else:
            self.set_ready()

    def play_wake_feedback(self, gate, awake, message):
        error = None
        try:
            if not self.closed.is_set():
                play_wake_cue(awake)
        except (ImportError, OSError, RuntimeError) as problem:
            error = str(problem)
        self.events.put(("wake_feedback", (gate, message, error)))

    def poll(self):
        self.poll_timer = None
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
                self.set_ready(value)
            elif event == "wake_text":
                self.handle_wake_text(*value)
            elif event == "wake_feedback":
                gate, message, error = value
                if error:
                    self.append("NOTICE", f"Could not play the wake-mode chime. {error}")
                if gate is self.wake_gate and message:
                    self.start_turn(text=message, dictated=True)
                else:
                    self.set_ready()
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
                    self.start_turn(audio=result, wake_gate=self.wake_gate)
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
            self.poll_timer = self.root.after(40, self.poll)

    def close(self):
        self.closed.set()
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
                    self.chat.close()
                    self.root.destroy()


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


class NotebookWindow:
    def __init__(self, owner):
        self.notebook = owner.notebook
        self.entries = []
        self.items = []
        self.view_kind = "notes"
        self.list_title = ""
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
                groups = self.notebook.notes_by_topic(phrase)
                empty = "No notes match your search." if phrase else "You haven’t saved any notes yet."
                self.show_content("Search results" if phrase else "All notes", "" if groups else empty, groups=groups)
            elif view == "topic":
                phrase = self.search.get().strip()
                entries = self.notebook.notes_by_topic(phrase, topic=title).get(title, [])
                empty = "No notes in this topic match your search." if phrase else "This topic is empty."
                self.show_content(title, "\n\n".join(entries) if entries else empty)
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

    def show_content(self, title, text, *, groups=None):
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
        for topic, notes in (groups or {}).items():
            self.body.insert("end", topic + "\n", "topic")
            self.body.insert("end", "\n\n".join(notes) + "\n\n")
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
        if view != "tasks":
            self.remove_button.configure(text="Cancel reminder" if view == "reminders" else "Remove")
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
                when = self.ask("Reminder time", "When? For example, ‘in 10 minutes’ or ‘tomorrow at 9 AM’.")
                if when is not None:
                    self.change(lambda: self.notebook.planner.add_reminder(text, parse_when(when)))

    def remove_entry(self):
        item = self.selected_item()
        if item is None:
            return
        if self.view_kind == "reminders":
            self.change(lambda: self.notebook.planner.cancel_reminder(item.id))
        elif self.view_kind == "list" and messagebox.askyesno("Remove item", f"Remove ‘{item.body}’ from your list?", parent=self.window):
            self.change(lambda: self.notebook.remove_list_item(self.list_title, item.body))


def main():
    # pythonw has no console streams, but download libraries write progress to them.
    if sys.stdout is None or sys.stderr is None:
        fallback = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = fallback
        if sys.stderr is None:
            sys.stderr = fallback

    root = tk.Tk()
    Quack(root)
    root.mainloop()


if __name__ == "__main__":
    main()
