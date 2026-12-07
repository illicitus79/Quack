import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path


PROJECT = Path(__file__).resolve().parent
MODEL_DIR = PROJECT / "models"
SETTINGS_PATH = PROJECT / "data" / "settings.json"
DEFAULT_CHAT_MODEL = "granite3.1-moe:3b"
DEFAULT_PIPER_VOICE = "en_US-lessac-low"
MAX_AWAKE_MUSIC_VOLUME = 5
WHISPER_MODELS = ("tiny.en", "base.en", "small.en", "medium.en", "large-v3-turbo", "large-v3")
QWEN_MODELS = {
    "Qwen3-TTS 0.6B CustomVoice": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "Qwen3-TTS 1.7B CustomVoice": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
}
EXPRESSIVE_ENGINE = "Qwen3-TTS 1.7B CustomVoice"
AUTOMATIC_STYLE = "Automatic"
PIPER_ENGINE = "Piper"
SPEECH_ENGINES = (PIPER_ENGINE, *QWEN_MODELS)
SPEAKERS = ("Ryan", "Aiden", "Vivian", "Serena", "Uncle_Fu", "Dylan", "Eric", "Ono_Anna", "Sohee")
STYLES = {
    "Neutral": "",
    "Warm": "Speak warmly and kindly, with a gentle, reassuring tone.",
    "Cheerful": "Speak with genuine happiness, bright energy, and a light upbeat tone.",
    "Calm": "Speak calmly and softly, at a steady and relaxed pace.",
    "Excited": "Speak with enthusiasm and lively, expressive intonation.",
    "Concerned": "Speak with gentle concern and compassion, without sounding alarmed.",
    "Custom": "",
}
VOICE_STYLES = (*STYLES, AUTOMATIC_STYLE)


@dataclass(frozen=True)
class Settings:
    wake_phrase: str = "Hey Quack"
    sleep_phrase: str = "Go to sleep"
    awake_music: bool = False
    awake_music_volume: int = 2
    chat_model: str = DEFAULT_CHAT_MODEL
    whisper_model: str = "tiny.en"
    whisper_device: str = "CPU"
    speech_engine: str = PIPER_ENGINE
    piper_voice: str = DEFAULT_PIPER_VOICE
    qwen_speaker: str = "Ryan"
    qwen_device: str = "CPU"
    style: str = "Neutral"
    custom_style: str = ""
    setup_check_ollama: bool = True
    setup_show_progress: bool = True
    setup_write_log: bool = True
    setup_test_microphone: bool = True
    setup_preview_voice: bool = True
    polish_dictated_notes: bool = True
    live_reply_text: bool = True
    cpu_chat_for_qwen_cuda: bool = False
    buffer_qwen_sentences: bool = False
    accelerated_qwen_cuda: bool = False
    reply_echo_filter: bool = False
    reply_volume: int = 100
    strict_wake_detection: bool = True
    split_list_items_with_model: bool = False
    default_reminder_time: str = "9 AM"
    keep_in_tray: bool = False
    start_with_windows: bool = False
    windows_notifications: bool = False
    push_to_talk_hotkey_enabled: bool = False
    push_to_talk_hotkey: str = "Ctrl+Alt+Space"
    chat_reads_notebook: bool = False
    remember_chat: bool = False
    show_reply_timing: bool = False
    compressed_qwen_voice: bool = False
    compressed_voice_folder: str = ""

    @property
    def qwen_cuda_voice(self):
        return self.speech_engine in QWEN_MODELS and self.qwen_device == "CUDA"

    @property
    def compressed_voice_selected(self):
        """The 4-bit copy exists only for the 1.7B voice on CUDA."""
        return self.compressed_qwen_voice and self.speech_engine == EXPRESSIVE_ENGINE and self.qwen_device == "CUDA"

    @property
    def automatic_expression(self):
        return self.speech_engine == EXPRESSIVE_ENGINE and self.style == AUTOMATIC_STYLE

    def voice_instruction(self, text="", *, context="", previous="", slower=False):
        if self.speech_engine != EXPRESSIVE_ENGINE:
            return None
        style = self.style
        if self.automatic_expression:
            from quack_expression import sentence_tone

            style = sentence_tone(text, context=context, previous=previous)
        instruction = self.custom_style if style == "Custom" else STYLES[style]
        if slower:
            instruction = f"{instruction} Speak more slowly, with a short pause at natural phrase boundaries.".strip()
        return instruction or None


def load_settings(path=None):
    path = path or SETTINGS_PATH
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            return Settings()
    except (OSError, ValueError):
        return Settings()
    settings = {
        field.name: values[field.name]
        for field in fields(Settings)
        if type(values.get(field.name)) is type(field.default)
    }
    if not 1 <= settings.get("awake_music_volume", Settings.awake_music_volume) <= MAX_AWAKE_MUSIC_VOLUME:
        settings.pop("awake_music_volume", None)
    if not 10 <= settings.get("reply_volume", Settings.reply_volume) <= 100:
        settings.pop("reply_volume", None)
    for key, choices in {
        "speech_engine": SPEECH_ENGINES, "qwen_speaker": SPEAKERS, "style": VOICE_STYLES,
        "whisper_device": ("CPU", "CUDA"), "qwen_device": ("CPU", "CUDA"),
    }.items():
        if settings.get(key) not in choices:
            settings.pop(key, None)
    return Settings(**settings)


def save_settings(settings, path=None):
    path = path or SETTINGS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary_path = Path(output.name)
            json.dump(asdict(settings), output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
