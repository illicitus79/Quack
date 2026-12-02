import math
import queue
import threading
from collections import deque

from quack_audio import Microphone, pcm_to_wav


SAMPLE_RATE = 16_000
WINDOW = 512
CONTEXT = 64
PAUSE_SECONDS = 2
PAUSE_WINDOWS = math.ceil(PAUSE_SECONDS * SAMPLE_RATE / WINDOW)
MAX_TURN_WINDOWS = 30 * SAMPLE_RATE // WINDOW


class SpeechBoundary:
    """Keep the start of speech and finish an utterance after sustained silence."""

    def __init__(self):
        self.before_speech = deque(maxlen=13)
        self.frames = []
        self.voiced = 0
        self.quiet = 0

    def accept(self, pcm, probability):
        if not self.frames:
            self.before_speech.append(pcm)
            self.voiced = self.voiced + 1 if probability >= 0.5 else 0
            if self.voiced >= 3:
                self.frames = list(self.before_speech)
                return "started", None
            return None, None

        self.frames.append(pcm)
        self.quiet = self.quiet + 1 if probability < 0.35 else 0
        if self.quiet < PAUSE_WINDOWS and len(self.frames) < MAX_TURN_WINDOWS:
            return None, None
        # Preserve a little tail for the recognizer, but drop the waiting silence.
        end = len(self.frames) - max(0, self.quiet - 6)
        return "turn", pcm_to_wav(b"".join(self.frames[:end]), SAMPLE_RATE)


class HandsFreeListener:
    def __init__(self, notify):
        self.notify = notify
        self.microphone = Microphone()
        self.audio = queue.Queue(maxsize=128)
        self.stopped = threading.Event()

    def _offer(self, data):
        if self.stopped.is_set():
            return
        try:
            self.audio.put_nowait(data)
        except queue.Full:
            pass

    def start(self):
        self.microphone.start(self._offer)
        threading.Thread(target=self._detect, daemon=True).start()

    def close(self):
        self.stopped.set()
        self.microphone.close()

    def _event(self, name, value=None):
        if not self.stopped.is_set():
            self.notify((name, (self, value)))

    def _detect(self):
        try:
            self._detect_turn()
        except Exception as error:
            self._event("hands_free_error", str(error))

    def _detect_turn(self):
        import av
        import numpy as np
        from faster_whisper.vad import get_vad_model

        # Use the recurrent session bundled with the pinned faster-whisper version.
        session = get_vad_model().session
        hidden = np.zeros((1, 1, 128), dtype=np.float32)
        cell = np.zeros_like(hidden)
        features = np.zeros((1, CONTEXT + WINDOW), dtype=np.float32)
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        pending = bytearray()
        boundary = SpeechBoundary()
        while not self.stopped.is_set():
            try:
                data = self.audio.get(timeout=0.2)
            except queue.Empty:
                continue
            frame = av.AudioFrame.from_ndarray(
                np.frombuffer(data, dtype="<i2").reshape(1, -1), format="s16", layout="mono",
            )
            frame.sample_rate = self.microphone.rate
            for converted in resampler.resample(frame):
                pending.extend(converted.to_ndarray().tobytes())
            while len(pending) >= 2 * WINDOW and not self.stopped.is_set():
                pcm = bytes(pending[:2 * WINDOW])
                del pending[:2 * WINDOW]
                samples = np.frombuffer(pcm, dtype="<i2")
                features[0, CONTEXT:] = np.clip(samples * (2 / 32768), -1, 1)
                result, hidden, cell = session.run(None, {"input": features, "h": hidden, "c": cell})
                features[0, :CONTEXT] = features[0, -CONTEXT:]
                event, audio = boundary.accept(pcm, float(result.item()))
                if event == "started":
                    self._event("hands_free_speech")
                elif event == "turn":
                    self._event("hands_free_turn", audio)
                    return
