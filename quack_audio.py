import io
import os
import shutil
import threading
import wave
from array import array
from importlib.util import find_spec
from pathlib import Path

from quack_config import DEFAULT_PIPER_VOICE, PIPER_ENGINE, Settings
from quack_gguf import CompressedVoice, engine_folder, missing_files
from quack_models import expressive_python, piper_voices, qwen_downloaded, qwen_runtime_ready, whisper_path
from quack_qwen import QwenVoice

PROJECT = Path(__file__).resolve().parent
MODEL_DIR = PROJECT / "models"
WHISPER_DIR = MODEL_DIR / "tiny.en"
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
WHISPER_SAMPLE_RATE = 16_000
VOICE_NAME = "en_US-lessac-low.onnx"
VOICE_PATH = MODEL_DIR / "en" / "en_US" / "lessac" / "low" / VOICE_NAME
_local_cuda_dlls = ()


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


def compressed_voice_ready(settings):
    return settings.compressed_voice_selected and not missing_files(engine_folder(settings.compressed_voice_folder))


def playback_ready(settings):
    if compressed_voice_ready(settings):
        return True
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


def _microphone_samples(audio):
    import numpy as np

    # Quack already captures mono PCM. Read its WAV wrapper directly before Whisper.
    with wave.open(audio, "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("Expected 16-bit mono microphone audio.")
        rate = wav.getframerate()
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")

    if samples.size and rate != WHISPER_SAMPLE_RATE:
        from av import AudioFrame, AudioResampler

        frame = AudioFrame.from_ndarray(samples.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = rate
        resampler = AudioResampler(format="s16", layout="mono", rate=WHISPER_SAMPLE_RATE)
        frames = resampler.resample(frame) + resampler.resample(None)
        samples = np.concatenate([frame.to_ndarray()[0] for frame in frames]) if frames else samples[:0]

    return samples.astype(np.float32) / 32768.0


def _load_whisper_cuda_libraries():
    global _local_cuda_dlls
    if _local_cuda_dlls or os.name != "nt" or not qwen_runtime_ready("CUDA"):
        return
    names = ("cublas64_12.dll", "cudnn64_9.dll")
    if all(shutil.which(name) for name in names):
        return
    folder = expressive_python("CUDA").parent.parent / "Lib" / "site-packages" / "torch" / "lib"
    if all((folder / name).is_file() for name in names):
        from ctypes import WinDLL

        # CTranslate2 can reuse these DLLs from Quack's CUDA runtime without a PATH change.
        with os.add_dll_directory(str(folder)):
            _local_cuda_dlls = tuple(WinDLL(str(folder / name)) for name in names)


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
        # Plain Python on purpose. NumPy releases the interpreter lock here and then waits to get it
        # back, which stalls this callback while a reply is being generated and spoken.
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
    def __init__(self, settings=None, *, on_notice=None):
        self.settings = settings or Settings()
        self.on_notice = on_notice
        self.recognizer = None
        self.recognizer_lock = threading.Lock()
        self.voice = None
        self.qwen = None
        self.compressed = None
        self.compressed_problem = ""  # Set once the compressed voice has been given up on.
        self.last_voice_timing = {}

    @property
    def streaming(self):
        """True while the compressed voice is the one that will speak."""
        return (not self.compressed_problem and not (self.compressed and self.compressed.failed)
                and compressed_voice_ready(self.settings))

    def _compressed(self):
        if self.compressed is None:
            self.compressed = CompressedVoice(engine_folder(self.settings.compressed_voice_folder))
        return self.compressed

    def _check_compressed(self):
        """Say once why the compressed voice is not being used."""
        if self.compressed_problem or not self.settings.compressed_voice_selected or self.streaming:
            return
        if self.compressed is not None and self.compressed.failed:
            self.compressed_problem = self.compressed.failed
            self.compressed.close()
        else:
            folder = engine_folder(self.settings.compressed_voice_folder)
            self.compressed_problem = f"The compressed voice has files missing from {folder}."
        if self.on_notice is not None:
            self.on_notice(f"{self.compressed_problem} Using the standard Qwen voice, with chat on the CPU.")

    def synthesize(self, text, *, context="", previous="", slower=False, cancelled=None):
        """Return WAV bytes, or a stream that can be played while it is generated. None if cancelled."""
        self._check_compressed()
        if self.streaming:
            instruction = self.settings.voice_instruction(text, context=context, previous=previous, slower=slower)
            voice = self._compressed()
            try:
                audio = voice.stream(text, self.settings.qwen_speaker, instruction, cancelled)
            except (OSError, RuntimeError):
                if voice.closed or (cancelled is not None and cancelled.is_set()):
                    return None
                if not voice.failed:
                    raise
                self._check_compressed()
            else:
                self.last_voice_timing = {"load": audio.load} if audio is not None else {}
                return audio
        return self.to_wav(text, context=context, previous=previous, slower=slower, cancelled=cancelled)

    def preload(self):
        """Start loading the compressed voice so that the first reply does not wait for it."""
        if not self.streaming:
            return
        try:
            self._compressed().start()
        except (OSError, RuntimeError):
            pass  # The first sentence reports it.

    def release(self):
        """Give back the compressed voice's GPU memory until it is next needed."""
        if self.compressed is not None:
            self.compressed.unload()

    def cancel_pending(self):
        if self.compressed is not None:
            self.compressed.cancel()

    def transcribe(self, audio, *, hotwords=None):
        samples = _microphone_samples(audio)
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
                if cuda:
                    _load_whisper_cuda_libraries()
                self.recognizer = WhisperModel(
                    str(path), device="cuda" if cuda else "cpu", compute_type="float16" if cuda else "int8",
                    cpu_threads=min(8, os.cpu_count() or 1), local_files_only=True,
                )
            segments, _ = self.recognizer.transcribe(
                samples, language="en", beam_size=1,
                condition_on_previous_text=False, hotwords=hotwords,
            )
            return " ".join(part.text.strip() for part in segments if part.text.strip())

    def to_wav(self, text, *, context="", previous="", slower=False, cancelled=None):
        if self.settings.speech_engine != PIPER_ENGINE:
            if self.qwen is None:
                if not (qwen_runtime_ready(self.settings.qwen_device) and qwen_downloaded(self.settings.speech_engine)):
                    raise RuntimeError("Install the Qwen runtime and download its model from Settings first.")
                self.qwen = QwenVoice(self.settings, self.on_notice)
            wav = self.qwen.to_wav(text, context=context, previous=previous, slower=slower, cancelled=cancelled)
            self.last_voice_timing = self.qwen.last_timing
            return wav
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
        if self.compressed is not None:
            voice, self.compressed = self.compressed, None
            voice.close()
        if self.qwen is not None:
            voice, self.qwen = self.qwen, None
            voice.close()
