import io
import wave
import winsound
from array import array
from importlib.util import find_spec
from pathlib import Path


PROJECT = Path(__file__).resolve().parent
MODEL_DIR = PROJECT / "models"
WHISPER_DIR = MODEL_DIR / "tiny.en"
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
VOICE_NAME = "en_US-lessac-low.onnx"
VOICE_PATH = MODEL_DIR / "en" / "en_US" / "lessac" / "low" / VOICE_NAME


def audio_is_ready():
    return (
        all(find_spec(name) is not None for name in ("sounddevice", "faster_whisper", "piper"))
        and all((WHISPER_DIR / name).is_file() for name in WHISPER_FILES)
        and VOICE_PATH.is_file()
        and VOICE_PATH.with_suffix(".onnx.json").is_file()
    )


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
    def __init__(self):
        self.recognizer = None
        self.voice = None

    def transcribe(self, audio):
        from faster_whisper.audio import decode_audio

        samples = decode_audio(audio, sampling_rate=16000)
        if not samples.size:
            return ""
        peak = float(max(abs(samples.min()), abs(samples.max())))
        if peak < 0.002:
            return ""
        if peak < 0.15:
            samples *= min(12, 0.15 / peak)
        if self.recognizer is None:
            from faster_whisper import WhisperModel

            self.recognizer = WhisperModel(
                str(WHISPER_DIR), device="cpu", compute_type="int8",
                cpu_threads=4, local_files_only=True,
            )
        segments, _ = self.recognizer.transcribe(
            samples, language="en", beam_size=1,
            condition_on_previous_text=False,
        )
        return " ".join(part.text.strip() for part in segments if part.text.strip())

    def to_wav(self, text):
        if self.voice is None:
            from piper import PiperVoice

            self.voice = PiperVoice.load(VOICE_PATH)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            self.voice.synthesize_wav(text, wav)
        return buffer.getvalue()

    def say(self, text):
        winsound.PlaySound(self.to_wav(text), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
