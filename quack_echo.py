import threading
import time
from collections import deque


class PlaybackEcho:
    """Remove the strongest recent playback match from a microphone window."""

    def __init__(self, sample_rate):
        self.sample_rate = sample_rate
        self.blocks = deque(maxlen=65)  # About 1.3 seconds of 20 ms output blocks.
        self.last_output = 0.0
        self.reference_end = 0
        self.next_reference = None
        self.gain = 0.0
        self.lock = threading.Lock()

    def record_output(self, pcm, rate):
        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        if rate != self.sample_rate:
            count = round(samples.size * self.sample_rate / rate)
            samples = np.interp(np.arange(count) * rate / self.sample_rate,
                                np.arange(samples.size), samples).astype(np.float32)
        with self.lock:
            if time.monotonic() - self.last_output > 0.8:
                self.blocks.clear()
            self.blocks.append(samples)
            self.reference_end += samples.size
            self.last_output = time.monotonic()

    def filter_mic(self, pcm):
        import numpy as np

        with self.lock:
            if not self.blocks or time.monotonic() - self.last_output > 0.8:
                self.next_reference = None
                return pcm
            blocks = tuple(self.blocks)
            reference_end = self.reference_end

        mic = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        reference = np.concatenate(blocks)
        if mic.size < 64 or reference.size < mic.size:
            return pcm
        reference_start = reference_end - reference.size
        energy = float(mic @ mic)

        if self.next_reference is not None:
            expected = self.next_reference - reference_start
            if 0 <= expected <= reference.size - mic.size:
                echo = reference[expected:expected + mic.size]
                echo_energy = float(echo @ echo)
                correlation = float(mic @ echo)
                predicted_power = echo_energy * self.gain**2
                if abs(correlation) >= 0.8 * (energy * echo_energy)**0.5 and echo_energy > 0 and energy > 0:
                    self.gain = 0.8 * self.gain + 0.2 * correlation / echo_energy
                elif predicted_power > 0.45 * energy:
                    self.next_reference = None  # Playback timing changed. Find a new match.
                if self.next_reference is not None:
                    self.next_reference += mic.size
                    return self._subtract(mic, echo)
            else:
                self.next_reference = None

        if energy == 0:
            return pcm

        # Search at 4 kHz, then check the match at the original sample rate.
        coarse_mic, coarse_ref = mic[::4], reference[::4]
        dot = np.correlate(coarse_ref, coarse_mic, mode="valid")
        power = np.concatenate(([0.0], np.cumsum(coarse_ref**2, dtype=np.float64)))
        size = coarse_mic.size
        nearby = power[size:] - power[:-size]
        score = np.abs(dot) / np.sqrt(np.maximum(nearby * float(coarse_mic @ coarse_mic), 1))
        offset = 4 * int(np.argmax(score))

        first = max(0, offset - 6)
        last = min(reference.size - mic.size, offset + 6)
        matches = np.correlate(reference[first:last + mic.size], mic, mode="valid")
        index = int(np.argmax(np.abs(matches)))
        echo = reference[first + index:first + index + mic.size]
        echo_energy = float(echo @ echo)
        correlation = float(matches[index])
        if echo_energy <= 0 or abs(correlation) < 0.8 * (energy * echo_energy) ** 0.5:
            return pcm
        self.gain = correlation / echo_energy
        self.next_reference = reference_start + first + index + mic.size
        return self._subtract(mic, echo)

    def _subtract(self, mic, echo):
        import numpy as np

        estimate = self.gain * echo
        residual = mic - estimate
        # Small reflections should not keep the command listener's speech detector open.
        if float(residual @ residual) < 0.04 * float(estimate @ estimate):
            return bytes(mic.size * 2)
        return np.clip(residual, -32768, 32767).astype("<i2").tobytes()
