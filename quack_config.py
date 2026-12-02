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
WHISPER_MODELS = ("tiny.en", "base.en", "small.en", "medium.en", "large-v3-turbo", "large-v3")
QWEN_MODELS = {
    "Qwen3-TTS 0.6B CustomVoice": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "Qwen3-TTS 1.7B CustomVoice": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
}
EXPRESSIVE_ENGINE = "Qwen3-TTS 1.7B CustomVoice"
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


@dataclass(frozen=True)
class Settings:
    wake_phrase: str = "Hey Quack"
    sleep_phrase: str = "Go to sleep"
    chat_model: str = DEFAULT_CHAT_MODEL
    whisper_model: str = "tiny.en"
    whisper_device: str = "CPU"
    speech_engine: str = PIPER_ENGINE
    piper_voice: str = DEFAULT_PIPER_VOICE
    qwen_speaker: str = "Ryan"
    qwen_device: str = "CPU"
    style: str = "Neutral"
    custom_style: str = ""

    def voice_instruction(self):
        if self.speech_engine != EXPRESSIVE_ENGINE:
            return None
        return (self.custom_style if self.style == "Custom" else STYLES[self.style]) or None


def load_settings(path=None):
    path = path or SETTINGS_PATH
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            return Settings()
    except (OSError, ValueError):
        return Settings()
    allowed = {field.name for field in fields(Settings)}
    settings = {key: value for key, value in values.items() if key in allowed and isinstance(value, str)}
    for key, choices in {
        "speech_engine": SPEECH_ENGINES, "qwen_speaker": SPEAKERS, "style": STYLES,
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
