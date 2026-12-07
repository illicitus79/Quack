import os
import queue
import threading
import tkinter as tk
from dataclasses import fields
from functools import partial
from tkinter import filedialog, ttk

from quack_audio import Microphone, Speech, compressed_voice_ready, playback_ready, transcription_ready
from quack_chat import split_sentences
from quack_config import EXPRESSIVE_ENGINE, MAX_AWAKE_MUSIC_VOLUME, PIPER_ENGINE, SPEAKERS, SPEECH_ENGINES, VOICE_STYLES, Settings
from quack_gguf import engine_folder, missing_files
from quack_models import (
    PIPER_VOICES, WHISPER_MODELS, download_piper, download_qwen, download_whisper,
    install_qwen_acceleration, install_qwen_runtime, piper_choices, piper_voices,
    qwen_acceleration_ready, qwen_downloaded, qwen_runtime_ready,
    whisper_choices, whisper_path,
)
from quack_planner import clock_time
from quack_playback import ReplyPlayback
from quack_shell import parse_hotkey
from quack_setup import SETUP_LOG, log_setup, safe_detail
from quack_theme import BODY, BORDER, INK, LIGHT_ACCENT, MUTED, PAPER, SOFT, WHITE
from quack_wake import WakeGate


SETUP_OPTIONS = {
    "setup_check_ollama": "Check Ollama when Settings opens",
    "setup_show_progress": "Show detailed setup progress and Retry",
    "setup_write_log": "Write local setup, error and speed logs",
    "setup_test_microphone": "Enable the microphone test",
    "setup_preview_voice": "Enable voice previews",
    "polish_dictated_notes": "Clean up dictated notes before saving",
    "live_reply_text": "Show reply text sentence by sentence",
    "cpu_chat_for_qwen_cuda": "Run Ollama on CPU when using a Qwen CUDA voice",
    "buffer_qwen_sentences": "Prepare one Qwen CUDA sentence ahead during playback",
    "accelerated_qwen_cuda": "Use accelerated Qwen CUDA synthesis",
    "reply_echo_filter": "Filter speaker echo for spoken reply controls",
}
# Optional features. All are off by default so a small PC behaves as before.
CONVERSATION_OPTIONS = {
    "split_list_items_with_model": (
        "Split spoken list items with the chat model",
        "For “milk eggs and bread” said without commas. Adds one short model call to that turn.",
    ),
    "chat_reads_notebook": (
        "Let the chat model read matching notebook entries",
        "For “When do the bins go out?” Small models such as granite add details that are not "
        "there, so check the entries Quack shows.",
    ),
    "remember_chat": (
        "Remember the conversation between sessions",
        "Saves the last few messages on this PC. New chat clears them.",
    ),
    "show_reply_timing": ("Show reply timing in the conversation", "Where the delay went, after each spoken reply."),
}
WINDOWS_OPTIONS = {
    "keep_in_tray": (
        "Keep running in the tray when closed",
        "Reminders still appear. Automatic listening stops while Quack is hidden.",
    ),
    "start_with_windows": ("Start Quack when I sign in", "Starts quietly, in the tray if that is on."),
    "windows_notifications": ("Also show reminders as Windows notifications", "The popup still appears."),
    "push_to_talk_hotkey_enabled": (
        "Push-to-talk hotkey in any program", "Press once to talk and again to send.",
    ),
}
EXTRA_OPTIONS = {**CONVERSATION_OPTIONS, **WINDOWS_OPTIONS}


class Preferences:
    def __init__(self, owner):
        self.owner = owner
        original = owner.settings
        self.vars = {
            field.name: tk.StringVar(owner.root, getattr(original, field.name))
            for field in fields(Settings) if isinstance(field.default, str)
        }
        self.music_enabled = tk.BooleanVar(owner.root, original.awake_music)
        self.music_volume = tk.IntVar(owner.root, original.awake_music_volume)
        self.reply_volume = tk.IntVar(owner.root, original.reply_volume)
        self.strict_wake_detection = tk.BooleanVar(owner.root, original.strict_wake_detection)
        self.setup_options = {
            field: tk.BooleanVar(owner.root, getattr(original, field))
            for field in (*SETUP_OPTIONS, *EXTRA_OPTIONS, "compressed_qwen_voice")
        }
        self.window = tk.Toplevel(owner.root, bg=PAPER, padx=18, pady=14)
        self.window.title("Quack · Settings")
        self.window.geometry("820x640")
        self.window.minsize(760, 620)
        self.window.transient(owner.root)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _event: self.close())
        self.events = queue.Queue()
        self.combos = []
        self.working = False
        self.checking_ollama = False
        self.stop_audio = None
        self.retry = None
        self.chat_models = None
        self.chat_offline = False
        self.status = tk.StringVar(self.window)
        self.build()
        self.window.grab_set()
        self.poll_timer = self.window.after(100, self.poll)
        if original.setup_check_ollama:
            self.refresh_models()

    def build(self):
        tk.Label(self.window, text="Settings", font=("Georgia", 22, "bold"), bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 8))
        tabs = ttk.Notebook(self.window)
        tabs.pack(fill="both", expand=True)
        center = self.tab(tabs, "Model & audio")
        self.build_center(center)
        listening = self.tab(tabs, "Wake & sleep")
        self.entry(listening, 0, "Wake phrase", "wake_phrase")
        self.entry(listening, 1, "Sleep phrase", "sleep_phrase")
        self.note(listening, 2, "Wake mode waits for your wake phrase at the start of an utterance. Once awake, say the sleep phrase on its own. A pause sends each turn.")
        tk.Checkbutton(
            listening, text="Strict wake detection", variable=self.strict_wake_detection,
            bg=PAPER, fg=INK, activebackground=PAPER, selectcolor=PAPER, font=BODY, anchor="w",
        ).grid(row=3, column=0, columnspan=2, sticky="w")
        self.note(listening, 4, "Reduces false wakes by checking the phrase without a hint to Whisper.")
        ttk.Separator(listening).grid(row=5, column=0, columnspan=2, sticky="ew", pady=(6, 12))
        tk.Checkbutton(
            listening, text="Play quiet music while awake", variable=self.music_enabled, command=self.sync,
            bg=PAPER, fg=INK, activebackground=PAPER, selectcolor=PAPER, font=BODY, anchor="w",
        ).grid(row=6, column=0, columnspan=2, sticky="w")
        self.label(listening, 7, "Music volume (%)")
        self.music_scale = tk.Scale(
            listening, from_=1, to=MAX_AWAKE_MUSIC_VOLUME, orient="horizontal", resolution=1,
            variable=self.music_volume, length=180, bg=PAPER, fg=INK, font=BODY,
            troughcolor=SOFT, activebackground=LIGHT_ACCENT, highlightbackground=PAPER,
        )
        self.music_scale.grid(row=7, column=1, sticky="w")
        self.note(listening, 8, "Music plays between turns and pauses when you speak or Quack replies.")

        options = self.tab(tabs, "Setup options")
        for row, (field, label) in enumerate(SETUP_OPTIONS.items()):
            button = tk.Checkbutton(options, text=label, variable=self.setup_options[field], command=self.sync,
                                    bg=PAPER, fg=INK, activebackground=PAPER, selectcolor=PAPER, font=BODY)
            button.grid(row=row, column=0, columnspan=2, sticky="w", pady=3)
            self.option_buttons.append(button)
            if field == "accelerated_qwen_cuda":
                self.acceleration_option = button
        row = len(SETUP_OPTIONS)
        self.reply_volume_scale = tk.Scale(
            options, label="Reply volume (%)", from_=10, to=100, orient="horizontal", resolution=1,
            variable=self.reply_volume, length=180, bg=PAPER, fg=INK, font=BODY,
            troughcolor=SOFT, activebackground=LIGHT_ACCENT, highlightbackground=PAPER,
        )
        self.reply_volume_scale.grid(row=row, column=0, columnspan=2, sticky="w", pady=(3, 0))
        self.note(options, row + 1, "Lower this if Quack's voice drowns out spoken reply controls.")
        self.acceleration_button = self.owner.button(options, "Install Qwen CUDA acceleration", self.install_acceleration)
        self.acceleration_button.grid(row=row + 2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.note(options, row + 3, "Audio tests open the microphone or load the voice only when you start a test.")

        self.build_extras(self.tab(tabs, "Extras"))

        footer = tk.Frame(self.window, bg=PAPER)
        footer.pack(side="bottom", fill="x", pady=(10, 0), before=tabs)
        self.progress = ttk.Progressbar(footer, mode="determinate")
        self.progress.pack(fill="x")
        status_label = tk.Label(footer, textvariable=self.status, bg=PAPER, fg=INK, font=BODY,
                                justify="left", anchor="w")
        status_label.pack(fill="x", pady=(6, 8))
        status_label.bind("<Configure>", lambda event: status_label.configure(wraplength=event.width - 4))
        self.retry_button = self.owner.button(footer, "Retry", self.retry_action)
        self.retry_button.pack(side="left")
        self.log_button = self.owner.button(footer, "Open log", self.open_log)
        self.log_button.pack(side="left", padx=(8, 0))
        self.copy_button = self.owner.button(footer, "Copy log", self.copy_log)
        self.copy_button.pack(side="left", padx=(8, 0))
        self.save_button = self.owner.button(footer, "Apply settings", self.apply, filled=True)
        self.save_button.pack(side="right")
        self.owner.button(footer, "Close", self.close).pack(side="right", padx=(0, 8))
        self.sync()

    def build_extras(self, extras):
        columns = []
        for column, options in enumerate((CONVERSATION_OPTIONS, WINDOWS_OPTIONS)):
            extras.columnconfigure(column, weight=1, uniform="extras")
            frame = tk.Frame(extras, bg=PAPER)
            frame.grid(row=0, column=column, sticky="new", padx=(0, 12))
            frame.columnconfigure(1, weight=1)
            row = 0
            for field, (label, explanation) in options.items():
                button = tk.Checkbutton(frame, text=label, variable=self.setup_options[field], command=self.sync,
                                        bg=PAPER, fg=INK, activebackground=PAPER, selectcolor=PAPER, font=BODY)
                button.grid(row=row, column=0, columnspan=2, sticky="w")
                self.option_buttons.append(button)
                self.note(frame, row + 1, explanation).configure(wraplength=330)
                row += 2
            columns.append((frame, row))
        conversation, row = columns[0]
        self.entry(conversation, row, "Time for a day without one", "default_reminder_time")
        self.note(conversation, row + 1, "Used for “remind me tomorrow” or a task due “Friday”.").configure(wraplength=330)
        windows, row = columns[1]
        self.entry(windows, row, "Hotkey", "push_to_talk_hotkey")

    def build_center(self, center):
        center.columnconfigure(0, weight=1, uniform="model_cards")
        center.columnconfigure(1, weight=1, uniform="model_cards")
        left = tk.Frame(center, bg=PAPER)
        left.grid(row=0, column=0, sticky="new", padx=(0, 7))
        chat = self.card(left, "Ollama assistant")
        self.chat_status = self.note(chat, 1, "Checking Ollama…")
        self.chat_menu = self.combo(chat, 2, "Chat model", "chat_model", (self.vars["chat_model"].get(),))
        self.refresh_button = self.actions(chat, 3, ("Refresh models", self.refresh_models))[0]

        microphone = self.card(left, "Whisper & microphone")
        self.whisper_status = self.note(microphone, 1, "")
        self.whisper_menu = self.combo(microphone, 2, "Whisper model", "whisper_model", whisper_choices())
        self.combo(microphone, 3, "Whisper device", "whisper_device", ("CPU", "CUDA"))
        self.whisper_button, self.mic_button = self.actions(
            microphone, 4, ("Download model", self.download_selected_whisper), ("Test microphone", self.test_microphone),
        )

        right = tk.Frame(center, bg=PAPER)
        right.grid(row=0, column=1, sticky="new", padx=(7, 0))
        voice = self.card(right, "Speech & expression")
        self.voice_status = self.note(voice, 1, "")
        self.combo(voice, 2, "Speech model", "speech_engine", SPEECH_ENGINES)
        self.piper_panel = tk.Frame(voice, bg=WHITE)
        self.piper_panel.columnconfigure(1, weight=1)
        self.piper_panel.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.piper_menu = self.combo(self.piper_panel, 0, "Piper voice", "piper_voice", piper_choices())
        self.piper_button = self.actions(self.piper_panel, 1, ("Download voice", self.download_selected_piper))[0]

        self.qwen_panel = tk.Frame(voice, bg=WHITE)
        self.qwen_panel.columnconfigure(1, weight=1)
        self.qwen_panel.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.combo(self.qwen_panel, 0, "Qwen speaker", "qwen_speaker", SPEAKERS)
        self.combo(self.qwen_panel, 1, "Qwen device", "qwen_device", ("CPU", "CUDA"))
        self.style_menu = self.combo(self.qwen_panel, 2, "Voice style", "style", VOICE_STYLES)
        self.style_entry = self.entry(self.qwen_panel, 3, "Custom instruction", "custom_style")
        self.runtime_button, self.qwen_button = self.actions(
            self.qwen_panel, 4, ("Install runtime", self.install_runtime), ("Download model", self.download_selected_qwen),
        )
        self.compressed_option = tk.Checkbutton(
            self.qwen_panel, text="Use the compressed 4-bit voice (faster)", command=self.sync,
            variable=self.setup_options["compressed_qwen_voice"],
            bg=WHITE, fg=INK, activebackground=WHITE, selectcolor=WHITE, font=BODY,
        )
        self.compressed_option.grid(row=5, column=0, columnspan=2, sticky="w")
        self.option_buttons = [self.compressed_option]
        self.folder_row = tk.Frame(self.qwen_panel, bg=WHITE)
        self.folder_row.columnconfigure(1, weight=1)
        self.folder_row.grid(row=6, column=0, columnspan=2, sticky="ew")
        self.folder_entry = self.entry(self.folder_row, 0, "Voice folder", "compressed_voice_folder")
        self.folder_entry.bind("<KeyRelease>", lambda _event: self.sync())
        self.browse_button = self.owner.button(self.folder_row, "Browse", self.choose_voice_folder)
        self.browse_button.grid(row=0, column=2, padx=(6, 0))
        self.preview_button = self.actions(voice, 4, ("Preview voice", self.preview_voice))[0]

    def actions(self, parent, row, *actions):
        frame = tk.Frame(parent, bg=WHITE)
        frame.grid(row=row, column=0, columnspan=2, sticky="w", pady=(6, 2))
        buttons = []
        for label, command in actions:
            button = self.owner.button(frame, label, command)
            button.pack(side="left", padx=(0, 6))
            buttons.append(button)
        return buttons

    @staticmethod
    def card(parent, title):
        frame = tk.Frame(parent, bg=WHITE, padx=12, pady=8, highlightbackground=BORDER, highlightthickness=1)
        frame.pack(fill="x", pady=(0, 8))
        frame.columnconfigure(1, weight=1)
        tk.Label(frame, text=title, bg=WHITE, fg=INK, font=(BODY[0], 12, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w",
        )
        return frame

    def tab(self, tabs, title):
        frame = tk.Frame(tabs, bg=PAPER, padx=14, pady=13)
        frame.columnconfigure(1, weight=1)
        tabs.add(frame, text=title)
        return frame

    @staticmethod
    def label(parent, row, label):
        tk.Label(parent, text=label, bg=parent["bg"], fg=INK, font=BODY).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=4)

    def entry(self, parent, row, label, field):
        self.label(parent, row, label)
        widget = ttk.Entry(parent, textvariable=self.vars[field])
        widget.grid(row=row, column=1, sticky="ew", pady=4)
        return widget

    def combo(self, parent, row, label, field, choices):
        self.label(parent, row, label)
        widget = ttk.Combobox(parent, textvariable=self.vars[field], values=choices, state="readonly", width=20)
        widget.grid(row=row, column=1, sticky="ew", pady=4)
        widget.bind("<<ComboboxSelected>>", self.selection_changed)
        self.combos.append(widget)
        return widget

    @staticmethod
    def note(parent, row, text):
        color = parent["bg"]
        label = tk.Label(parent, text=text, bg=color, fg=MUTED, font=BODY, anchor="w", justify="left",
                         wraplength=300 if color == WHITE else 500)
        label.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(2, 6))
        return label

    def draft(self):
        return Settings(
            **{key: var.get().strip() for key, var in self.vars.items()},
            **{key: var.get() for key, var in self.setup_options.items()},
            awake_music=self.music_enabled.get(), awake_music_volume=self.music_volume.get(),
            strict_wake_detection=self.strict_wake_detection.get(),
            reply_volume=self.reply_volume.get(),
        )

    def sync(self):
        settings = self.draft()
        self.music_scale.configure(state="normal" if settings.awake_music else "disabled")
        available = "disabled" if self.working else "normal"
        self.reply_volume_scale.configure(state=available)
        for combo in self.combos:
            combo.configure(state="disabled" if self.working else "readonly")
        for button in self.option_buttons:
            button.configure(state=available)
        acceleration_ready = qwen_acceleration_ready()
        self.acceleration_option.configure(state=available if acceleration_ready else "disabled")
        self.acceleration_button.configure(
            state=available if qwen_runtime_ready("CUDA") and not acceleration_ready else "disabled",
            text="Qwen CUDA acceleration installed" if acceleration_ready else "Install Qwen CUDA acceleration",
        )
        self.refresh_button.configure(state=available)
        self.mic_button.configure(state=available if settings.setup_test_microphone else "disabled")
        self.save_button.configure(state=available)
        self.retry_button.configure(state=available if self.retry else "disabled")
        for button in (self.log_button, self.copy_button):
            button.configure(state="normal" if SETUP_LOG.is_file() else "disabled")

        if self.chat_offline:
            chat_state = "Ollama unavailable. Start Ollama, then refresh."
        elif self.chat_models is None:
            chat_state = "Checking Ollama…" if self.working and self.checking_ollama else "Refresh models to check Ollama."
        elif settings.chat_model in self.chat_models:
            chat_state = "Ollama connected · Model ready"
        else:
            chat_state = "Ollama connected · Selected model missing. Pull it in Ollama, then refresh."
        self.chat_status.configure(text=chat_state)

        whisper_present = whisper_path(settings.whisper_model) is not None
        if transcription_ready(settings):
            whisper_state = f"Model installed · {settings.whisper_device} selected"
        elif whisper_present:
            whisper_state = "Model installed · Audio dependencies missing"
        else:
            whisper_state = "Whisper model needs a download."
        self.whisper_status.configure(text=whisper_state)
        self.whisper_button.configure(state=available if not whisper_present and settings.whisper_model in WHISPER_MODELS else "disabled")
        voice_ready = playback_ready(settings)
        self.preview_button.configure(state=available if voice_ready and settings.setup_preview_voice else "disabled")
        if settings.speech_engine == PIPER_ENGINE:
            self.qwen_panel.grid_remove()
            self.piper_panel.grid()
            present = settings.piper_voice in piper_voices()
            self.piper_button.configure(state=available if not present and settings.piper_voice in PIPER_VOICES else "disabled")
            state = "Piper ready · CPU" if voice_ready else "Piper runtime missing" if present else "Piper voice needs a download."
            self.voice_status.configure(text=state)
            return
        self.piper_panel.grid_remove()
        self.qwen_panel.grid()
        expressive = settings.speech_engine == EXPRESSIVE_ENGINE
        self.style_menu.configure(state="readonly" if expressive and not self.working else "disabled")
        self.style_entry.configure(state=available if expressive and settings.style == "Custom" else "disabled")
        offered = expressive and settings.qwen_device == "CUDA"
        self.compressed_option.configure(state=available if offered else "disabled")
        if settings.compressed_voice_selected:
            self.folder_row.grid()
            for widget in (self.folder_entry, self.browse_button):
                widget.configure(state=available)
            if compressed_voice_ready(settings):
                self.voice_status.configure(text="Compressed voice ready · Chat model runs on the GPU too")
            else:
                self.voice_status.configure(text="Compressed voice files are not in this folder.")
        else:
            self.folder_row.grid_remove()
        runtime = qwen_runtime_ready(settings.qwen_device)
        model = qwen_downloaded(settings.speech_engine)
        self.runtime_button.configure(state="disabled" if runtime else available)
        self.qwen_button.configure(state="disabled" if model else available)
        runtime_state = f"{settings.qwen_device} runtime ready" if runtime else f"{settings.qwen_device} runtime missing"
        model_state = "Model ready" if model else "Model missing"
        if not settings.compressed_voice_selected:
            self.voice_status.configure(text=f"{runtime_state} · {model_state}")

    def choose_voice_folder(self):
        current = engine_folder(self.vars["compressed_voice_folder"].get())
        chosen = filedialog.askdirectory(
            parent=self.window, title="Folder with the compressed voice", mustexist=True,
            initialdir=current if current.is_dir() else None,
        )
        if chosen:
            self.vars["compressed_voice_folder"].set(os.path.normpath(chosen))
            self.sync()

    def selection_changed(self, _event):
        if self.retry is not None:
            self.retry = None
            self.status.set("")
        self.sync()

    def show_progress(self, message, current=None, total=None, unit="bytes"):
        if total:
            if str(self.progress["mode"]) == "indeterminate":
                self.progress.stop()
            self.progress.configure(mode="determinate", maximum=total, value=min(current, total))
            if unit == "bytes":
                message += f" · {current / 1024**2:,.1f} / {total / 1024**2:,.1f} MiB"
        elif str(self.progress["mode"]) != "indeterminate":
            self.progress.configure(mode="indeterminate", maximum=100, value=0)
            self.progress.start(16)
        self.status.set(message)

    def run(self, status, task, *, update_models=False, stop_audio=None):
        if self.working:
            return
        self.working = True
        self.checking_ollama = update_models
        self.stop_audio = stop_audio
        self.retry = None
        show_progress = self.setup_options["setup_show_progress"].get()
        logger = log_setup if self.setup_options["setup_write_log"].get() else None
        if show_progress or stop_audio:
            self.show_progress(status)
        else:
            self.status.set(status)
        self.sync()

        def report(message, current=None, total=None, unit="bytes"):
            if show_progress or stop_audio:
                self.events.put(("progress", (message, current, total, unit)))

        def worker():
            if logger:
                logger(status)
            try:
                result = task(report if show_progress or stop_audio else None)
            except Exception as error:
                detail = safe_detail(error) or type(error).__name__
                if logger:
                    logger(f"{status} failed: {type(error).__name__}: {detail}")
                retry = None
                if show_progress and stop_audio is None:
                    retry = lambda: self.run(status, task, update_models=update_models)
                self.events.put(("result", (False, detail, update_models, retry)))
            else:
                message = f"Found {len(result)} local Ollama models." if update_models else result
                if logger:
                    logger(message)
                self.events.put(("result", (True, result, update_models, None)))

        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        while True:
            try:
                kind, event = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                self.show_progress(*event)
                continue
            success, result, models, self.retry = event
            self.working = False
            self.checking_ollama = False
            self.stop_audio = None
            self.progress.stop()
            show_progress = self.setup_options["setup_show_progress"].get()
            self.progress.configure(mode="determinate", maximum=100, value=100 if success and show_progress else 0)
            if models:
                self.chat_offline = not success
                if success:
                    self.chat_models = result
                    choices = tuple(dict.fromkeys((*result, self.vars["chat_model"].get())))
                    self.chat_menu.configure(values=choices)
                    result = f"Found {len(result)} local Ollama models."
            self.whisper_menu.configure(values=whisper_choices())
            self.piper_menu.configure(values=piper_choices())
            if not success:
                result = " ".join(result.split())
                if len(result) > 180:
                    result = result[:179] + "…"
            self.status.set(result)
            self.sync()
        self.poll_timer = self.window.after(100, self.poll)

    def refresh_models(self):
        self.run("Checking Ollama and its installed models…", lambda _report: self.owner.chat.list_models(), update_models=True)

    def retry_action(self):
        if not self.working and self.retry is not None:
            self.retry()

    def open_log(self):
        try:
            os.startfile(SETUP_LOG)
        except OSError as error:
            self.status.set(f"Could not open the setup log. {error.strerror or error}")

    def copy_log(self):
        try:
            log = SETUP_LOG.read_text(encoding="utf-8")
            self.window.clipboard_clear()
            self.window.clipboard_append(log)
        except (OSError, tk.TclError) as error:
            self.status.set(f"Could not copy the setup log. {error}")
        else:
            if not self.working:
                self.status.set("Setup log copied.")

    def download_selected_whisper(self):
        model = self.vars["whisper_model"].get()
        self.setup_action(f"Downloading Whisper {model}…", download_whisper, model, f"Whisper {model} is ready.")

    def download_selected_piper(self):
        voice = self.vars["piper_voice"].get()
        self.setup_action(f"Downloading Piper {voice}…", download_piper, voice, f"Piper {voice} is ready.")

    def install_runtime(self):
        device = self.vars["qwen_device"].get()
        logger = log_setup if self.setup_options["setup_write_log"].get() else None
        install = partial(install_qwen_runtime, log=logger)
        self.setup_action(f"Installing the Qwen {device} runtime…", install, device, f"Qwen {device} runtime is ready.")

    def install_acceleration(self):
        logger = log_setup if self.setup_options["setup_write_log"].get() else None

        def task(report):
            install_qwen_acceleration(report=report, log=logger)
            return "Qwen CUDA acceleration is installed. Enable it in Setup options."

        self.run("Installing Qwen CUDA acceleration…", task)

    def download_selected_qwen(self):
        engine = self.vars["speech_engine"].get()
        self.setup_action(f"Downloading {engine}…", download_qwen, engine, f"{engine} is ready.")

    def setup_action(self, status, action, selection, message):
        def task(report):
            action(selection, report=report)
            return message

        self.run(status, task)

    def test_microphone(self):
        if not self.setup_options["setup_test_microphone"].get():
            return
        stop = threading.Event()

        def task(report):
            microphone = Microphone()
            try:
                microphone.start(on_audio=lambda _samples: None)
                for _ in range(30):
                    if stop.wait(0.1):
                        return "Microphone test stopped."
                    report("Speak now · Microphone input level", microphone.level, 32768, "level")
            finally:
                microphone.close()
            if microphone.peak < 164:
                return "No clear input detected. Check the default microphone in Windows Sound settings."
            return f"Microphone signal detected · Peak {microphone.peak / 32768:.0%}."

        self.run("Opening the default microphone…", task, stop_audio=stop.set)

    def preview_voice(self):
        settings = self.draft()
        if not settings.setup_preview_voice:
            return
        if not playback_ready(settings):
            self.status.set("Install the selected speech model and runtime first.")
            return
        if settings.speech_engine == EXPRESSIVE_ENGINE and settings.style == "Custom" and not settings.custom_style:
            self.status.set("Enter a custom voice instruction or select a preset style.")
            self.style_entry.focus_set()
            return
        playback = ReplyPlayback(volume=settings.reply_volume)

        def task(report):
            speech = Speech(settings, on_notice=report)
            text = "Hi, I'm Quack. Glad you're here. This is how my voice sounds."
            sentences = (text,)
            if settings.automatic_expression:
                sentences = split_sentences("That's wonderful news! You worked hard for this.")
            try:
                previous = ""
                for sentence in sentences:
                    if playback.stopped.is_set():
                        break
                    wav = speech.synthesize(sentence, previous=previous, cancelled=playback.synthesis_cancelled)
                    if wav is None:
                        break
                    report("Playing the voice preview…")
                    playback.play(wav, sentence)
                    previous = sentence
                return "Voice preview stopped." if playback.stopped.is_set() else "Voice preview complete."
            finally:
                playback.finish()
                speech.close()

        self.run("Generating a preview with the selected voice…", task, stop_audio=lambda: playback.command("stop"))

    def apply(self):
        if self.working:
            return
        settings = self.draft()
        before = self.owner.settings
        try:
            WakeGate(settings.wake_phrase, settings.sleep_phrase)
            try:
                clock_time(settings.default_reminder_time)
            except ValueError:
                raise ValueError("Enter the default reminder time as, for example, 9 AM or 17:30.") from None
            if settings.push_to_talk_hotkey_enabled:
                parse_hotkey(settings.push_to_talk_hotkey)
            if (settings.whisper_model, settings.whisper_device) != (before.whisper_model, before.whisper_device):
                if not transcription_ready(settings):
                    raise ValueError("Download the selected Whisper model before applying.")
                if settings.whisper_device == "CUDA":
                    from ctranslate2 import get_cuda_device_count

                    if get_cuda_device_count() == 0:
                        raise ValueError("Whisper CUDA requires a supported NVIDIA GPU and CTranslate2 CUDA runtime.")
            if (settings.speech_engine, settings.piper_voice, settings.qwen_device) != (before.speech_engine, before.piper_voice, before.qwen_device) and not playback_ready(settings):
                raise ValueError("Set up the selected speech model before applying.")
            if settings.speech_engine == EXPRESSIVE_ENGINE and settings.style == "Custom" and not settings.custom_style:
                raise ValueError("Enter a custom voice instruction or select a preset style.")
            if settings.compressed_voice_selected and not compressed_voice_ready(settings):
                folder = engine_folder(settings.compressed_voice_folder)
                raise ValueError(f"{folder} is missing {missing_files(folder)[0]}. Choose the compressed voice folder.")
            self.owner.apply_settings(settings)
        except (ValueError, RuntimeError, OSError) as error:
            self.status.set(str(error))
            return
        self.close()

    def show(self):
        self.window.deiconify()
        self.window.lift()
        self.window.grab_set()

    def close(self):
        if self.stop_audio is not None:
            self.stop_audio()
            self.status.set("Stopping the audio test…")
            return
        was_active = self.owner.settings_active
        self.owner.settings_active = False
        if self.working:
            self.window.grab_release()
            self.window.withdraw()
        else:
            self.window.after_cancel(self.poll_timer)
            self.window.destroy()
            self.owner.preferences = None
        if was_active and not self.owner.busy:
            self.owner.set_ready()
        if was_active:
            self.owner.resume_models()
