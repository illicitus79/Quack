"""The compressed (4-bit GGUF) copy of the Qwen voice, run by qwentts.cpp in its own process.

Audio arrives in small pieces while a sentence is still being generated. Everything the engine
needs lives in one folder outside the project. See docs/COMPRESSED_VOICE.md.
`python quack_gguf.py FOLDER` is the voice process.
"""
import base64
import json
import os
import queue
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

from quack_chat import speech_pieces
from quack_config import MODEL_DIR


PREFIX = "QUACK_GGUF "
SAMPLE_RATE = 24_000
TALKER = "qwen-talker-1.7b-customvoice-Q4_K_M.gguf"
TOKENIZER = "qwen-tokenizer-12hz-Q4_K_M.gguf"
NEEDED_FILES = (
    "engine/qwentts_cpp/_binding.py", "engine/qwentts_cpp/lib/qwen.dll", "engine/qwentts_cpp/lib/ggml-cuda.dll",
    "cuda/cublas64_13.dll", "cuda/cublasLt64_13.dll", f"models/{TALKER}", f"models/{TOKENIZER}",
)
MAX_TOKENS = 700  # About a minute of speech. The engine is built with room for no more.
START_TIMEOUT = 90  # Seconds to wait for the first audio, including loading the model.


def engine_folder(setting):
    return Path(setting.strip()).expanduser() if setting.strip() else MODEL_DIR / "compressed-voice"


def missing_files(folder):
    return [name for name in NEEDED_FILES if not (folder / name).is_file()]


class StreamedAudio:
    """One sentence of 16-bit mono audio that can be played while the rest is still arriving.

    It offers the parts of a `wave` reader that playback uses.
    """

    def __init__(self, cancelled=None):
        self.condition = threading.Condition()
        self.buffer = bytearray()
        self.cancelled = cancelled
        self.done = False
        self.error = None
        self.requested = time.monotonic()
        self.load = 0.0  # Seconds this sentence waited for the model to load.
        self.generate = None  # Seconds spent generating, known at the end.
        self.size = 0

    def feed(self, pcm):
        with self.condition:
            self.buffer += pcm
            self.size += len(pcm)
            self.condition.notify_all()

    def finish(self, *, generate=None, error=None):
        with self.condition:
            if not self.done:
                self.done, self.generate, self.error = True, generate, error
                self.condition.notify_all()

    def wait_to_start(self, timeout):
        """Wait for the first audio. False if the caller gave up first."""
        deadline = time.monotonic() + timeout
        with self.condition:
            while not (self.size or self.done):
                if self.cancelled is not None and self.cancelled.is_set():
                    return False
                if time.monotonic() >= deadline:
                    raise TimeoutError
                self.condition.wait(0.05)
        return True

    @property
    def seconds(self):
        return self.size / 2 / SAMPLE_RATE

    def getnchannels(self):
        return 1

    def getsampwidth(self):
        return 2

    def getframerate(self):
        return SAMPLE_RATE

    def readframes(self, count):
        wanted = count * 2
        with self.condition:
            while len(self.buffer) < wanted and not self.done:
                if self.cancelled is not None and self.cancelled.is_set():
                    return b""
                self.condition.wait(0.05)
            pcm = bytes(self.buffer[:wanted])
            del self.buffer[:wanted]
        return pcm

    def __enter__(self):
        return self

    def __exit__(self, *_exc_info):
        return False


class CompressedVoice:
    """Start the voice process and hand out sentences as streams."""

    def __init__(self, folder):
        self.folder = folder
        self.process = None
        self.streams = {}
        self.number = 0
        self.failed = ""  # Why the engine stopped working, if it did.
        self.closed = False
        self.lock = threading.RLock()

    def start(self):
        """Load the model now. Returns without waiting for it."""
        with self.lock:
            if self.closed:
                raise RuntimeError("The voice engine has closed.")
            if self.process is not None and self.process.poll() is None:
                return
            self.streams = {}
            self.process = self._launch()
            threading.Thread(target=self._read, args=(self.process, self.streams), daemon=True).start()

    def _launch(self):
        python = Path(sys.executable).with_name("python.exe")
        return subprocess.Popen(
            [str(python), "-u", __file__, str(self.folder)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, text=True, encoding="utf-8",
            # Keep NVIDIA's compiled-kernel cache with the engine rather than in the user profile.
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "CUDA_CACHE_PATH": str(self.folder / "cache")},
        )

    def stream(self, text, speaker, instruct, cancelled=None):
        """Return the audio as soon as it starts, or None if cancelled before then."""
        if cancelled is not None and cancelled.is_set():
            return None
        audio = StreamedAudio(cancelled)
        with self.lock:
            self.start()
            self.number += 1
            number = self.number
            self.streams[number] = audio
            self._send({"id": number, "text": text, "speaker": speaker, "instruct": instruct})
        try:
            started = audio.wait_to_start(START_TIMEOUT)
        except TimeoutError:
            self._fail("The compressed voice did not respond. The GPU may be out of memory.")
            self.unload()
            raise RuntimeError(self.failed) from None
        if not started:
            self.cancel(number)
            return None
        if audio.error and not audio.size:
            raise RuntimeError(audio.error)
        return audio

    def cancel(self, number=None):
        """Stop generating one sentence, or every unfinished one. The model stays loaded."""
        with self.lock:
            for waiting in [number] if number is not None else list(self.streams):
                audio = self.streams.pop(waiting, None)
                if audio is not None:
                    self._send({"cancel": waiting})
                    audio.finish()

    def _send(self, message):
        try:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError, AttributeError):
            pass  # The reader reports a process that has gone.

    def _fail(self, reason):
        self.failed = self.failed or reason

    def _read(self, process, streams):
        fatal = ""
        try:
            for line in process.stdout:
                if not line.startswith(PREFIX):
                    continue
                message = json.loads(line[len(PREFIX):])
                if "fatal" in message:
                    fatal = message["fatal"]
                elif "ready" in message:
                    for audio in list(streams.values()):
                        audio.load = round(time.monotonic() - audio.requested, 2)
                else:
                    self._deliver(message, streams)
        except (OSError, ValueError, KeyError):
            fatal = fatal or "The compressed voice sent an unreadable answer."
        finally:
            process.stdout.close()
            with self.lock:
                # Not a failure if Quack closed the process itself.
                unexpected = process is self.process
                if unexpected:
                    self.process = None
                    self._fail(fatal or "The compressed voice closed unexpectedly. Check free GPU memory.")
                for audio in list(streams.values()):
                    audio.finish(error=self.failed if unexpected else None)
                streams.clear()

    def _deliver(self, message, streams):
        number = message["id"]
        audio = streams.get(number)
        if audio is None:
            return  # Cancelled.
        if "pcm" in message:
            audio.feed(base64.b64decode(message["pcm"]))
            return
        if "error" in message:
            self._fail(message["error"])
        audio.finish(generate=message.get("generate"), error=message.get("error"))
        streams.pop(number, None)

    def unload(self):
        """Free the GPU memory. The next sentence loads the model again."""
        with self.lock:
            process, self.process = self.process, None
            for audio in list(self.streams.values()):
                audio.finish()
            self.streams = {}
        if process is not None:
            if process.poll() is None:
                process.terminate()
            try:
                process.stdin.close()
            except OSError:
                pass

    def close(self):
        self.closed = True
        self.unload()


def _load_engine(folder):
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(str(folder / "cuda"))
    sys.path.insert(0, str(folder / "engine"))
    from qwentts_cpp import QwenTTS

    return QwenTTS(folder / "models" / TALKER, folder / "models" / TOKENIZER, log_level="error")


def _to_pcm(samples):
    import numpy as np

    return np.rint(np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def _private_stdin():
    """Move the request pipe off standard input, and leave nothing there.

    On Windows, loading the engine's libraries hangs while another thread is waiting on a
    standard input pipe, because the libraries ask what kind of handle it is.
    """
    requests = os.fdopen(os.dup(0), "r", encoding="utf-8")
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    return requests


def _serve(folder, source, load=_load_engine):
    protocol = sys.stdout
    sys.stdout = sys.stderr  # Library output is separate from the JSON protocol.
    requests, cancelled = queue.Queue(), set()

    def send(**message):
        print(PREFIX + json.dumps(message), file=protocol, flush=True)

    def read():
        # A separate reader, so that a cancel is seen while a sentence is being generated.
        for line in source:
            message = json.loads(line)
            if "cancel" in message:
                cancelled.add(message["cancel"])
            else:
                requests.put(message)
        requests.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        voice = load(Path(folder))
        # The first generation sets up the GPU, so do it before anyone is waiting.
        for _ in voice.stream(text="Ready.", speaker="Ryan", max_new_tokens=MAX_TOKENS):
            pass
    except Exception as error:
        send(fatal=f"The compressed voice could not load: {error}")
        return
    send(ready=True)
    while (request := requests.get()) is not None:
        number = request["id"]
        try:
            began = time.perf_counter()
            for piece in speech_pieces(request["text"]):
                if number in cancelled:
                    break
                chunks = voice.stream(text=piece, speaker=request["speaker"], instruct=request["instruct"],
                                      max_new_tokens=MAX_TOKENS)
                with closing(chunks):
                    for samples, _rate in chunks:
                        if number in cancelled:
                            break
                        send(id=number, pcm=base64.b64encode(_to_pcm(samples)).decode("ascii"))
            send(id=number, done=True, generate=round(time.perf_counter() - began, 2))
        except Exception as error:
            send(id=number, error=f"The compressed voice failed: {error}")


if __name__ == "__main__":
    _serve(sys.argv[1], _private_stdin())
