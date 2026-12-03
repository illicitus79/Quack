import io
import os
import threading
import wave
from array import array
from importlib.util import find_spec
from pathlib import Path

from quack_config import DEFAULT_PIPER_VOICE, PIPER_ENGINE, Settings
from quack_models import piper_voices, qwen_downloaded, qwen_runtime_ready, whisper_path
from quack_qwen import QwenVoice

PROJECT = Path(__file__).resolve().parent
MODEL_DIR = PROJECT / "models"
WHISPER_DIR = MODEL_DIR / "tiny.en"
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
VOICE_NAME = "en_US-lessac-low.onnx"
VOICE_PATH = MODEL_DIR / "en" / "en_US" / "lessac" / "low" / VOICE_NAME


def audio_is_ready():
    settings = Settings()
    return transcription_ready(settings) and playback_ready(settings)


def _recognizer_path(model):
    if model == "tiny.en" and all((WHISPER_DIR / name).is_file() for name in WHISPER_FILES):
        return WHISPER_DIR
    return whisper_path(model)


def _piper_path(voice):
    if voice == DEFAULT_PIPER_VOICE and VOICE_PATH.is_file() and VOICE_PATH.with_suffix(".onnx.json").is_file():
        return VOICE_PATH
    return piper_voices().get(voice)


def transcription_ready(settings):
    return (all(find_spec(name) is not None for name in ("sounddevice", "faster_whisper"))
            and _recognizer_path(settings.whisper_model) is not None)


def playback_ready(settings):
    if settings.speech_engine == PIPER_ENGINE:
        return find_spec("piper") is not None and _piper_path(settings.piper_voice) is not None
    return qwen_runtime_ready(settings.qwen_device) and qwen_downloaded(settings.speech_engine)


def pcm_to_wav(samples, rate):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(samples)
    buffer.seek(0)
    return buffer


class Microphone:
    def __init__(self):
        self.stream = None
        self.frames = []
        self.rate = 0
        self.level = 0
        self.peak = 0
        self.on_audio = None

    def start(self, on_audio=None):
        import sounddevice as sd

        self.rate = int(sd.query_devices(kind="input")["default_samplerate"])
        self.frames.clear()
        self.level = 0
        self.peak = 0
        self.on_audio = on_audio
        self.stream = sd.RawInputStream(
            samplerate=self.rate, channels=1, dtype="int16", callback=self._capture,
        )
        try:
            self.stream.start()
        except Exception:
            self.stream.close()
            self.stream = None
            raise

    def _capture(self, data, _frames, _time, _status):
        samples = bytes(data)
        self.level = max(map(abs, array("h", samples)), default=0)
        self.peak = max(self.peak, self.level)
        if self.on_audio is None:
            self.frames.append(samples)
        else:
            self.on_audio(samples)

    def close(self):
        if self.stream is not None:
            stream, self.stream = self.stream, None
            try:
                stream.close()
            finally:
                self.on_audio = None

    def finish(self):
        self.close()
        samples = b"".join(self.frames)
        self.frames.clear()
        if len(samples) < self.rate // 2:
            return None
        return pcm_to_wav(samples, self.rate)


class Speech:
    def __init__(self, settings=None):
        self.settings = settings or Settings()
        self.recognizer = None
        self.recognizer_lock = threading.Lock()
        self.voice = None
        self.qwen = None

    def transcribe(self, audio, *, hotwords=None):
        from faster_whisper.audio import decode_audio

        samples = decode_audio(audio, sampling_rate=16000)
        if not samples.size:
            return ""
        peak = float(max(abs(samples.min()), abs(samples.max())))
        if peak < 0.002:
            return ""
        if peak < 0.15:
            samples *= min(12, 0.15 / peak)
        with self.recognizer_lock:
            if self.recognizer is None:
                from faster_whisper import WhisperModel

                path = _recognizer_path(self.settings.whisper_model)
                if path is None:
                    raise RuntimeError("Download the selected Whisper model in Settings first.")
                cuda = self.settings.whisper_device == "CUDA"
                self.recognizer = WhisperModel(
                    str(path), device="cuda" if cuda else "cpu", compute_type="float16" if cuda else "int8",
                    cpu_threads=min(8, os.cpu_count() or 1), local_files_only=True,
                )
            segments, _ = self.recognizer.transcribe(
                samples, language="en", beam_size=1,
                condition_on_previous_text=False, hotwords=hotwords,
            )
            return " ".join(part.text.strip() for part in segments if part.text.strip())

    def to_wav(self, text, *, context="", previous="", slower=False):
        if self.settings.speech_engine != PIPER_ENGINE:
            if self.qwen is None:
                if not playback_ready(self.settings):
                    raise RuntimeError("Install the Qwen runtime and download its model from Settings first.")
                self.qwen = QwenVoice(self.settings)
            return self.qwen.to_wav(text, context=context, previous=previous, slower=slower)
        self.prepare_playback()
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            self.voice.synthesize_wav(text, wav)
        return buffer.getvalue()

    def prepare_playback(self):
        if self.settings.speech_engine != PIPER_ENGINE or self.voice is not None:
            return
        from piper import PiperVoice

        path = _piper_path(self.settings.piper_voice)
        if path is None:
            raise RuntimeError("Download the selected Piper voice in Settings first.")
        self.voice = PiperVoice.load(path)

    def close(self):
        if self.qwen is not None:
            voice, self.qwen = self.qwen, None
            voice.close()
