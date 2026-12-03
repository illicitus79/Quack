import queue
import threading
import tkinter as tk
from dataclasses import fields
from tkinter import ttk

from quack_audio import playback_ready, transcription_ready
from quack_config import EXPRESSIVE_ENGINE, MAX_AWAKE_MUSIC_VOLUME, PIPER_ENGINE, SPEAKERS, SPEECH_ENGINES, STYLES, Settings
from quack_models import (
    PIPER_VOICES, WHISPER_MODELS, download_piper, download_qwen, download_whisper,
    install_qwen_runtime, piper_choices, piper_voices, qwen_downloaded, qwen_runtime_ready,
    whisper_choices, whisper_path,
)
from quack_theme import BODY, INK, LIGHT_ACCENT, MUTED, PAPER, SOFT
from quack_wake import WakeGate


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
        self.window = tk.Toplevel(owner.root, bg=PAPER, padx=18, pady=14)
        self.window.title("Quack · Settings")
        self.window.geometry("650x580")
        self.window.minsize(550, 525)
        self.window.transient(owner.root)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _event: self.close())
        self.events = queue.Queue()
        self.working = False
        self.status = tk.StringVar(self.window)
        self.build()
        self.window.grab_set()
        self.poll_timer = self.window.after(100, self.poll)
        self.refresh_models()

    def build(self):
        tk.Label(self.window, text="Settings", font=("Georgia", 22, "bold"), bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 8))
        tabs = ttk.Notebook(self.window)
        tabs.pack(fill="both", expand=True)
        listening = self.tab(tabs, "Wake & sleep")
        self.entry(listening, 0, "Wake phrase", "wake_phrase")
        self.entry(listening, 1, "Sleep phrase", "sleep_phrase")
        self.note(listening, 2, "Wake mode waits for your wake phrase at the start of an utterance. Once awake, say the sleep phrase on its own. A pause sends each turn.")
        ttk.Separator(listening).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 12))
        tk.Checkbutton(
            listening, text="Play quiet music while awake", variable=self.music_enabled, command=self.sync,
            bg=PAPER, fg=INK, activebackground=PAPER, selectcolor=PAPER, font=BODY, anchor="w",
        ).grid(row=4, column=0, columnspan=2, sticky="w")
        self.label(listening, 5, "Music volume (%)")
        self.music_scale = tk.Scale(
            listening, from_=1, to=MAX_AWAKE_MUSIC_VOLUME, orient="horizontal", resolution=1,
            variable=self.music_volume, length=180, bg=PAPER, fg=INK, font=BODY,
            troughcolor=SOFT, activebackground=LIGHT_ACCENT, highlightbackground=PAPER,
        )
        self.music_scale.grid(row=5, column=1, sticky="w")
        self.note(listening, 6, "Music plays between turns and pauses when you speak or Quack replies.")

        models = self.tab(tabs, "Assistant & microphone")
        self.chat_menu = self.combo(models, 0, "Ollama assistant", "chat_model", (self.vars["chat_model"].get(),))
        self.refresh_button = self.owner.button(models, "Refresh Ollama models", self.refresh_models)
        self.refresh_button.grid(row=1, column=1, sticky="w", pady=(0, 8))
        self.note(models, 2, "Quack lists local models already installed in Ollama. Use ollama pull to add others, then refresh this list.")
        self.whisper_menu = self.combo(models, 3, "Whisper transcription", "whisper_model", whisper_choices())
        self.combo(models, 4, "Whisper device", "whisper_device", ("CPU", "CUDA"))
        self.whisper_button = self.owner.button(models, "Download Whisper model", self.download_selected_whisper)
        self.whisper_button.grid(row=5, column=1, sticky="w", pady=(0, 5))
        self.whisper_status = self.note(models, 6, "")

        voice = self.tab(tabs, "Voice & expression")
        self.combo(voice, 0, "Speech model", "speech_engine", SPEECH_ENGINES)
        self.piper_panel = tk.Frame(voice, bg=PAPER)
        self.piper_panel.columnconfigure(1, weight=1)
        self.piper_panel.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.piper_menu = self.combo(self.piper_panel, 0, "Piper voice", "piper_voice", piper_choices())
        self.piper_button = self.owner.button(self.piper_panel, "Download Piper voice", self.download_selected_piper)
        self.piper_button.grid(row=1, column=1, sticky="w", pady=(0, 5))
        self.piper_status = self.note(self.piper_panel, 2, "")

        self.qwen_panel = tk.Frame(voice, bg=PAPER)
        self.qwen_panel.columnconfigure(1, weight=1)
        self.qwen_panel.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.combo(self.qwen_panel, 0, "Qwen speaker", "qwen_speaker", SPEAKERS)
        self.combo(self.qwen_panel, 1, "Qwen device", "qwen_device", ("CPU", "CUDA"))
        self.style_menu = self.combo(self.qwen_panel, 2, "Voice style", "style", tuple(STYLES))
        self.style_entry = self.entry(self.qwen_panel, 3, "Custom instruction", "custom_style")
        self.runtime_button = self.owner.button(self.qwen_panel, "Install Qwen runtime", self.install_runtime)
        self.runtime_button.grid(row=4, column=0, sticky="w", pady=(0, 5))
        self.qwen_button = self.owner.button(self.qwen_panel, "Download Qwen model", self.download_selected_qwen)
        self.qwen_button.grid(row=4, column=1, sticky="w", pady=(0, 5))
        self.qwen_status = self.note(self.qwen_panel, 5, "")

        footer = tk.Frame(self.window, bg=PAPER)
        footer.pack(fill="x", pady=(8, 0))
        tk.Label(footer, textvariable=self.status, bg=PAPER, fg=MUTED, font=BODY,
                 justify="left", anchor="w", wraplength=575).pack(fill="x", pady=(0, 6))
        self.save_button = self.owner.button(footer, "Apply settings", self.apply, filled=True)
        self.save_button.pack(side="right")
        self.owner.button(footer, "Close", self.close).pack(side="right", padx=(0, 8))
        self.sync()

    def tab(self, tabs, title):
        frame = tk.Frame(tabs, bg=PAPER, padx=14, pady=13)
        frame.columnconfigure(1, weight=1)
        tabs.add(frame, text=title)
        return frame

    @staticmethod
    def label(parent, row, label):
        tk.Label(parent, text=label, bg=PAPER, fg=INK, font=BODY).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=6)

    def entry(self, parent, row, label, field):
        self.label(parent, row, label)
        widget = ttk.Entry(parent, textvariable=self.vars[field])
        widget.grid(row=row, column=1, sticky="ew", pady=6)
        return widget

    def combo(self, parent, row, label, field, choices):
        self.label(parent, row, label)
        widget = ttk.Combobox(parent, textvariable=self.vars[field], values=choices, state="readonly")
        widget.grid(row=row, column=1, sticky="ew", pady=6)
        widget.bind("<<ComboboxSelected>>", lambda _event: self.sync())
        return widget

    @staticmethod
    def note(parent, row, text):
        label = tk.Label(parent, text=text, bg=PAPER, fg=MUTED, font=BODY, anchor="w", justify="left", wraplength=500)
        label.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(2, 10))
        return label

    def draft(self):
        return Settings(
            **{key: var.get().strip() for key, var in self.vars.items()},
            awake_music=self.music_enabled.get(), awake_music_volume=self.music_volume.get(),
        )

    def sync(self):
        settings = self.draft()
        self.music_scale.configure(state="normal" if settings.awake_music else "disabled")
        whisper_present = whisper_path(settings.whisper_model) is not None
        self.whisper_status.configure(text="Transcription model installed." if whisper_present else "This transcription model needs a download.")
        self.whisper_button.configure(state="normal" if not self.working and not whisper_present and settings.whisper_model in WHISPER_MODELS else "disabled")
        self.refresh_button.configure(state="disabled" if self.working else "normal")
        self.save_button.configure(state="disabled" if self.working else "normal")
        if settings.speech_engine == PIPER_ENGINE:
            self.qwen_panel.grid_remove()
            self.piper_panel.grid()
            present = settings.piper_voice in piper_voices()
            self.piper_status.configure(text="Piper voice installed." if present else "This Piper voice needs a download.")
            self.piper_button.configure(state="normal" if not self.working and not present and settings.piper_voice in PIPER_VOICES else "disabled")
            return
        self.piper_panel.grid_remove()
        self.qwen_panel.grid()
        expressive = settings.speech_engine == EXPRESSIVE_ENGINE
        self.style_menu.configure(state="readonly" if expressive else "disabled")
        self.style_entry.configure(state="normal" if expressive and settings.style == "Custom" else "disabled")
        runtime = qwen_runtime_ready(settings.qwen_device)
        model = qwen_downloaded(settings.speech_engine)
        self.runtime_button.configure(state="disabled" if self.working or runtime else "normal")
        self.qwen_button.configure(state="disabled" if self.working or model else "normal")
        hint = "Qwen 1.7B accepts a style or a custom emotion instruction." if expressive else "Qwen 0.6B uses the selected speaker’s default style."
        self.qwen_status.configure(text=hint + (" Runtime and model are ready." if runtime and model else " Install its runtime and download the model before applying."))

    def run(self, status, task, update_models=False):
        if self.working:
            return
        self.working = True
        self.status.set(status)
        self.sync()

        def worker():
            try:
                self.events.put((True, task(), update_models))
            except Exception as error:
                self.events.put((False, str(error), False))

        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            success, result, models = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.working = False
            if models:
                self.chat_menu.configure(values=tuple(dict.fromkeys((*result, self.vars["chat_model"].get()))))
            self.whisper_menu.configure(values=whisper_choices())
            self.piper_menu.configure(values=piper_choices())
            self.status.set(("Ollama model list refreshed." if models else "Setup complete.") if success else result)
            self.sync()
            if self.window.state() == "withdrawn":
                self.close()
                return
        self.poll_timer = self.window.after(100, self.poll)

    def refresh_models(self):
        self.run("Reading installed Ollama models…", self.owner.chat.list_models, update_models=True)

    def download_selected_whisper(self):
        model = self.vars["whisper_model"].get()
        self.run(f"Downloading Whisper {model}…", lambda: download_whisper(model))

    def download_selected_piper(self):
        voice = self.vars["piper_voice"].get()
        self.run(f"Downloading Piper {voice}…", lambda: download_piper(voice))

    def install_runtime(self):
        device = self.vars["qwen_device"].get()
        self.run(f"Installing the Qwen {device} runtime. This may take several minutes…", lambda: install_qwen_runtime(device))

    def download_selected_qwen(self):
        engine = self.vars["speech_engine"].get()
        self.run(f"Downloading {engine}. This may take several minutes…", lambda: download_qwen(engine))

    def apply(self):
        if self.working:
            return
        settings = self.draft()
        before = self.owner.settings
        try:
            WakeGate(settings.wake_phrase, settings.sleep_phrase)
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
