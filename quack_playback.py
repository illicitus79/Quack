import io
import queue
import re
import threading
import time
import wave
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from quack_echo import PlaybackEcho
from quack_wake import words


NAMED_COMMAND = re.compile(
    r"\bquack\b[\s,]+(?:please\s+)?(?:stop|pause|resume|continue)\b"
    r"(?:[\s,]+(?:speaking|talking))?(?:[\s,]+please)?(?=\s*[.!?;,]|\s*$)",
    re.IGNORECASE,
)


def _reply_command(command):
    # Whisper can hear the app name as “quick” in short commands.
    names = {"quack", "quick"}
    if len(command) > 1 and command[0] == "hey" and command[1] in names:
        command = command[2:]
    elif command and command[0] in names:
        command = command[1:]
    if command[:1] == ("please",):
        command = command[1:]
    if command[-1:] == ("please",):
        command = command[:-1]
    if command[-1:] in {("speaking",), ("talking",)}:
        command = command[:-1]
    if command and all(token == command[0] for token in command):
        command = command[:1]
    if command == ("continue",):
        return "resume"
    if command in {("stop",), ("pause",), ("resume",)}:
        return command[0]
    return None


def prefetch_sentences(chunks):
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(next, chunks, None)
        while (current := pending.result()) is not None:
            pending = executor.submit(next, chunks, None)
            yield current


class ReplyPlayback:
    def __init__(self, *, echo_sample_rate=None, volume=100):
        self.stopped = threading.Event()
        self.synthesis_cancelled = threading.Event()
        self.started = threading.Event()
        self.finished = threading.Event()
        self.resumed = threading.Event()
        self.resumed.set()
        self.lock = threading.Lock()
        self.current_words = ()
        self.recent_speech = deque(maxlen=8)
        self.echo_filter = PlaybackEcho(echo_sample_rate) if echo_sample_rate else None
        self.gain = volume / 100
        self.timer = None
        self.interrupted = False  # Paused or stopped, so its timings are not typical.

    @property
    def paused(self):
        return not self.resumed.is_set()

    def command(self, action):
        with self.lock:
            if self.stopped.is_set() or self.finished.is_set():
                return False
            if action in ("stop", "pause"):
                self.interrupted = True
            if action == "stop":
                self.stopped.set()
                self.cancel_synthesis()
            elif action == "pause" and not self.paused:
                self.resumed.clear()
            elif action == "resume" and self.paused:
                self.resumed.set()
            else:
                return False
            return True

    def wait_to_play(self):
        self.resumed.wait()
        return not self.stopped.is_set()

    def cancel_synthesis(self):
        self.synthesis_cancelled.set()
        self.resumed.set()

    def queued_sentences(self, sentences):
        while not self.synthesis_cancelled.is_set():
            try:
                sentence = sentences.get(timeout=0.1)
            except queue.Empty:
                continue
            if sentence is None:
                return
            yield sentence

    def finish(self):
        with self.lock:
            self.finished.set()

    def heard_command(self, text, *, mixed=False):
        candidates = (text,)
        if mixed:
            clauses = re.split(r"[.!?;\r\n]+", text)
            candidates = (text, *(match.group() for match in NAMED_COMMAND.finditer(text)), *clauses)
        with self.lock:
            now = time.monotonic()
            played = (self.current_words, *(spoken for until, spoken in self.recent_speech if now < until))
        for candidate in candidates:
            heard = words(candidate)
            action = _reply_command(heard)
            if action and not any(spoken[index:index + len(heard)] == heard
                                  for spoken in played for index in range(len(spoken))):
                return action
        return None

    def play(self, audio, text, on_start=None):
        """Play WAV bytes, or a stream that is still being generated."""
        import sounddevice as sd

        if not self.wait_to_play():
            return
        with wave.open(io.BytesIO(audio), "rb") if isinstance(audio, bytes) else audio as wav:
            channels, rate = wav.getnchannels(), wav.getframerate()
            widths = {1: "uint8", 2: "int16", 3: "int24", 4: "int32"}
            dtype = widths[wav.getsampwidth()]
            adjust_volume = self.gain != 1 and dtype == "int16"
            if adjust_volume:
                import numpy as np

            block = max(1, rate // 50)
            with self.lock:
                self.current_words = words(text)
            try:
                with sd.RawOutputStream(samplerate=rate, channels=channels, dtype=dtype, blocksize=block, latency="low") as output:
                    while not self.stopped.is_set():
                        if self.paused:
                            output.stop()
                            if not self.wait_to_play():
                                break
                            output.start()
                        pcm = wav.readframes(block)
                        if not pcm:
                            break
                        if adjust_volume:
                            samples = np.frombuffer(pcm, dtype="<i2")
                            pcm = np.rint(samples * self.gain).astype("<i2").tobytes()
                        if self.echo_filter is not None and channels == 1 and dtype == "int16":
                            self.echo_filter.record_output(pcm, rate)
                        output.write(pcm)
                        if on_start is not None:
                            on_start()
                            on_start = None
                    if self.stopped.is_set():
                        output.abort()
            finally:
                with self.lock:
                    self.recent_speech.append((time.monotonic() + 3.0, self.current_words))
                    self.current_words = ()
