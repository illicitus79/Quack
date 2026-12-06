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

    def __init__(self, *, pause_windows=PAUSE_WINDOWS, max_windows=MAX_TURN_WINDOWS, discard_long=False,
                 overlap_windows=0):
        self.pause_windows = pause_windows
        self.max_windows = max_windows
        self.discard_long = discard_long
        self.overlap_windows = overlap_windows
        self.windowed = False
        self.waiting_for_silence = False
        self.before_speech = deque(maxlen=13)
        self.frames = []
        self.voiced = 0
        self.quiet = 0

    def accept(self, pcm, probability):
        if self.waiting_for_silence:
            self.quiet = self.quiet + 1 if probability < 0.35 else 0
            if self.quiet >= self.pause_windows:
                self.waiting_for_silence = False
                self.quiet = 0
            return None, None
        if not self.frames:
            self.before_speech.append(pcm)
            self.voiced = self.voiced + 1 if probability >= 0.5 else 0
            if self.voiced >= 3:
                self.frames = list(self.before_speech)
                return "started", None
            return None, None

        self.frames.append(pcm)
        self.quiet = self.quiet + 1 if probability < 0.35 else 0
        if self.quiet < self.pause_windows:
            if len(self.frames) < self.max_windows:
                return None, None
            if self.discard_long:
                self.frames.clear()
                self.before_speech.clear()
                self.voiced = 0
                self.waiting_for_silence = True
                return None, None
            if self.overlap_windows:
                audio = pcm_to_wav(b"".join(self.frames), SAMPLE_RATE)
                self.frames = self.frames[-self.overlap_windows:]
                self.windowed = True
                return "window", audio
        # Preserve a little tail for the recognizer, but drop the waiting silence.
        end = len(self.frames) - max(0, self.quiet - 6)
        return "turn", pcm_to_wav(b"".join(self.frames[:end]), SAMPLE_RATE)


class HandsFreeListener:
    def __init__(self, notify, *, command_only=False, filter_audio=None):
        self.notify = notify
        self.command_only = command_only
        self.filter_audio = filter_audio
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
        boundary = self._boundary()
        recent_peak = 0.0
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
                if self.filter_audio is not None:
                    pcm = self.filter_audio(pcm)
                samples = np.frombuffer(pcm, dtype="<i2")
                gain = 2.0
                if self.command_only and self.filter_audio is not None:
                    peak = max(abs(int(samples.min())), abs(int(samples.max()))) / 32768.0
                    recent_peak = max(peak, recent_peak * 0.85)
                    gain = max(2.0, min(12.0, 0.35 / max(recent_peak, 0.001)))
                features[0, CONTEXT:] = np.clip(samples * (gain / 32768), -1, 1)
                result, hidden, cell = session.run(None, {"input": features, "h": hidden, "c": cell})
                features[0, :CONTEXT] = features[0, -CONTEXT:]
                event, audio = boundary.accept(pcm, float(result.item()))
                if event == "started":
                    self._event("hands_free_speech")
                elif event == "window":
                    self._event("hands_free_command_window", audio)
                elif event == "turn":
                    name = "hands_free_command_window" if boundary.windowed else "hands_free_turn"
                    self._event(name, audio)
                    if not self.command_only:
                        return
                    boundary = self._boundary()

    def _boundary(self):
        if self.command_only:
            if self.filter_audio is not None:
                # Continuous speaker bleed should not prevent a short command from reaching Whisper.
                return SpeechBoundary(pause_windows=10, max_windows=50, overlap_windows=22)
            return SpeechBoundary(pause_windows=10, max_windows=70, discard_long=True)
        return SpeechBoundary()
