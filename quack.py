import queue
import sqlite3
import threading
import tkinter as tk

from quack_audio import Microphone, Speech, playback_ready, transcription_ready
from quack_chat import OllamaChat
from quack_config import load_settings, save_settings
from quack_feedback import AwakeMusic, play_wake_cue
from quack_hands_free import PAUSE_SECONDS, HandsFreeListener
from quack_notebook import Notebook
from quack_playback import ReplyPlayback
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
        self.chat = OllamaChat(self.settings.chat_model)
        self.notebook = Notebook()
        self.notebook_window = None
        self.microphone = Microphone()
        self.speech = Speech(self.settings)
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
        self.closed = threading.Event()
        self.build()
        self.set_ready()
        self.root.after(40, self.poll)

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

    def append(self, role, text):
        self.transcript.configure(state="normal")
        if self.empty:
            self.transcript.delete("1.0", "end")
            self.empty = False
        if role == "NOTICE":
            self.transcript.insert("end", text + "\n\n", role)
        else:
            self.transcript.insert("end", role + "\n", role)
            self.transcript.insert("end", text + "\n\n", "REPLY")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def clear_chat(self):
        self.stop_hands_free_listener()
        self.chat.clear()
        self.show_empty()
        self.set_ready()

    def open_notebook(self):
        if self.notebook_window is None or not self.notebook_window.window.winfo_exists():
            self.notebook_window = NotebookWindow(self)
        self.notebook_window.refresh()
        self.notebook_window.window.lift()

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
        self.speech = Speech(settings)
        self.chat.model = settings.chat_model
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

    def start_turn(self, *, text=None, audio=None, wake_gate=None):
        self.busy = True
        self.stop_hands_free_listener()
        playback = ReplyPlayback() if wake_gate is None and self.voice_ready and self.speak_enabled.get() else None
        self.reply_playback = playback
        self.phase = ("Checking wake phrase" if wake_gate is not None and not wake_gate.awake
                      else "Transcribing" if audio is not None else "Reading message")
        self.status.set("")
        self.update_controls()
        threading.Thread(target=self.run_turn, args=(text, audio, playback, wake_gate), daemon=True).start()

    def run_turn(self, text, audio, playback, wake_gate=None):
        try:
            if audio is not None:
                if wake_gate is not None:
                    phrase = self.settings.sleep_phrase if wake_gate.awake else self.settings.wake_phrase
                    text = self.speech.transcribe(audio, hotwords=phrase)
                else:
                    text = self.speech.transcribe(audio)
                if wake_gate is not None:
                    self.events.put(("wake_text", (wake_gate, text)))
                    return
                if not text:
                    self.events.put(("ready", "No speech detected. Watch the input bars while speaking and try again."))
                    return
            if self.closed.is_set():
                return
            self.events.put(("YOU", text))
            answer = self.notebook.reply(text, suggest_topic=self.suggest_note_topic)
            if answer is None:
                self.events.put(("phase", "Thinking"))
                self.reply_to_chat(text, playback)
            else:
                self.events.put(("notebook_reply", answer))
                if playback is not None:
                    self.play_reply((answer,), playback)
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
        if playback is None:
            self.events.put(("QUACK", self.chat.reply(text)))
            return
        sentences = queue.Queue()
        history = self.chat.history[:]
        speaker = threading.Thread(
            target=self.play_reply, args=(iter(sentences.get, None), playback), kwargs={"prepare": True}, daemon=True,
        )
        speaker.start()
        try:
            answer = self.chat.reply(text, on_sentence=sentences.put, cancelled=playback.stopped)
            if answer is not None and not playback.stopped.is_set():
                self.events.put(("QUACK", answer))
        finally:
            sentences.put(None)
            speaker.join()
            playback.finish()
            if playback.stopped.is_set():
                self.chat.history = history

    def play_reply(self, sentences, playback, *, prepare=False):
        try:
            if prepare and not self.closed.is_set():
                self.speech.prepare_playback()
            for sentence in sentences:
                if self.closed.is_set() or not playback.wait_to_play():
                    return
                wav = self.speech.to_wav(sentence)
                if self.closed.is_set() or playback.stopped.is_set():
                    return
                if not playback.started.is_set():
                    playback.started.set()
                    self.events.put(("reply_started", playback))
                playback.play(wav, sentence)
        except Exception as error:
            if not playback.stopped.is_set():
                self.events.put(("NOTICE", f"Could not play the reply. {error}"))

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
            listener = HandsFreeListener(lambda event: self.hear_reply_command(playback, event), command_only=True)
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
        elif name == "hands_free_turn":
            command = playback.heard_command(self.speech.transcribe(value))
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
            self.start_turn(text=message)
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
                    self.start_turn(text=message)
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
            elif event == "notebook_reply":
                self.append("QUACK", value)
                if self.notebook_window is not None and self.notebook_window.window.winfo_exists():
                    self.notebook_window.refresh()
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
        self.root.after(40, self.poll)

    def close(self):
        self.closed.set()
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


class NotebookWindow:
    def __init__(self, owner):
        self.notebook = owner.notebook
        self.names = []
        self.items = []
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
        names_scroll = tk.Scrollbar(sidebar)
        names_scroll.pack(side="right", fill="y")
        self.navigation = tk.Listbox(
            sidebar, width=18, font=BODY, bg=WHITE, fg=INK, selectbackground=INK,
            selectforeground=WHITE, exportselection=False, relief="flat", borderwidth=0,
            highlightbackground=BORDER, yscrollcommand=names_scroll.set,
        )
        self.navigation.pack(side="left", fill="both", expand=True, padx=5, pady=6)
        self.navigation.bind("<<ListboxSelect>>", self.show_selection)
        names_scroll.configure(command=self.navigation.yview)

        reader = tk.Frame(panel, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        reader.pack(side="right", fill="both", expand=True)
        self.title = tk.Label(reader, font=("Bahnschrift", 15), bg=WHITE, fg=INK)
        self.title.pack(anchor="w", padx=12, pady=(9, 2))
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
        self.checklist.bind("<Double-Button-1>", self.toggle_item)
        self.checklist_scroll = tk.Scrollbar(reader, orient="horizontal", command=self.checklist.xview)
        self.checklist.configure(xscrollcommand=self.checklist_scroll.set)
        self.check_button = tk.Button(reader, text="Check off", command=self.toggle_item, font=BODY, bg=SOFT, fg=INK)
        self.search.trace_add("write", self.show_search)

    def show_search(self, *_args):
        self.navigation.selection_clear(0, "end")
        self.navigation.selection_set(0)
        self.navigation.see(0)
        self.show_selection()

    def refresh(self):
        selected = self.navigation.curselection()
        previous = self.names[selected[0] - 1] if selected and selected[0] else None
        try:
            self.names = self.notebook.lists()
        except (OSError, sqlite3.Error):
            self.show_content("Notebook unavailable", "Quack couldn’t open the local notebook.")
            return
        self.navigation.delete(0, "end")
        self.navigation.insert("end", "All notes", *self.names)
        index = self.names.index(previous) + 1 if previous in self.names else 0
        self.navigation.selection_set(index)
        self.show_selection()

    def show_selection(self, _event=None):
        selected = self.navigation.curselection()
        if not selected:
            return
        index = selected[0]
        try:
            if index == 0:
                phrase = self.search.get().strip()
                groups = self.notebook.notes_by_topic(phrase)
                empty = "No notes match your search." if phrase else "You haven’t saved any notes yet."
                self.show_content("Search results" if phrase else "All notes", "" if groups else empty, groups=groups)
            else:
                title = self.names[index - 1]
                loaded = self.notebook.read_checklist(title)
                items = loaded[1] if loaded is not None else []
                if items:
                    self.show_checklist(title, items)
                else:
                    self.show_content(title, "This list is empty.")
        except (OSError, sqlite3.Error):
            self.show_content("Notebook unavailable", "Quack couldn’t read the local notebook.")

    def show_content(self, title, text, *, groups=None):
        self.checklist.pack_forget()
        self.checklist.selection_clear(0, "end")
        self.checklist_scroll.pack_forget()
        self.check_button.pack_forget()
        self.items = []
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

    def show_checklist(self, title, items):
        selected = self.checklist.curselection()
        previous = self.items[selected[0]].body if selected and title == self.list_title else None
        self.list_title, self.items = title, items
        self.title.configure(text=title)
        self.body.pack_forget()
        self.check_button.pack(side="bottom", anchor="w", before=self.reader_scroll, padx=12, pady=8)
        self.checklist_scroll.pack(side="bottom", fill="x", before=self.reader_scroll)
        self.checklist.pack(side="left", fill="both", expand=True, padx=10, pady=5)
        self.reader_scroll.configure(command=self.checklist.yview)
        self.checklist.delete(0, "end")
        for index, item in enumerate(items):
            mark = "☑" if item.completed else "☐"
            self.checklist.insert("end", f"{mark}  {item.body}")
            if item.completed:
                self.checklist.itemconfigure(index, fg=MUTED)
            if item.body == previous:
                self.checklist.selection_set(index)
                self.checklist.see(index)
        self.update_item_button()

    def update_item_button(self, _event=None):
        selected = self.checklist.curselection()
        completed = bool(selected and self.items[selected[0]].completed)
        self.check_button.configure(text="Uncheck" if completed else "Check off", state="normal" if selected else "disabled")

    def toggle_item(self, _event=None):
        selected = self.checklist.curselection()
        if selected:
            item = self.items[selected[0]]
            try:
                self.notebook.set_list_item_completed(self.list_title, item.body, not item.completed)
            except (LookupError, OSError, sqlite3.Error):
                self.show_content("Notebook unavailable", "Quack couldn’t update this list item.")
            else:
                self.show_selection()
        return "break"


if __name__ == "__main__":
    root = tk.Tk()
    Quack(root)
    root.mainloop()
