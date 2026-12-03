import threading
import winsound

from quack_audio import pcm_to_wav
from quack_config import MAX_AWAKE_MUSIC_VOLUME


def wake_cue_pcm(awake, rate=24000):
    import numpy as np

    seconds = np.arange(round(rate * 0.40)) / rate
    clip = np.zeros_like(seconds)
    pitches = (523.25, 783.99) if awake else (659.25, 392.00)
    for start, duration, pitch in zip((0.0, 0.11), (0.21, 0.27), pitches):
        time = seconds - start
        portion = (time >= 0) & (time < duration)
        time = time[portion]
        envelope = np.minimum(time / 0.025, 1) * (1 - time / duration) ** 2
        angle = 2 * np.pi * pitch * time
        clip[portion] += envelope * (np.sin(angle) + 0.12 * np.sin(2 * angle))
    return (clip * (0.16 * 32767)).astype("<i2").tobytes()


def play_wake_cue(awake):
    wav = pcm_to_wav(wake_cue_pcm(awake), 24000)
    winsound.PlaySound(wav.getvalue(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)


def ambient_loop(rate):
    """Render a gentle four-chord pad with a seamless overlap at the loop point."""
    import numpy as np

    chords = ((130.81, 196.0, 246.94, 329.63), (110.0, 164.81, 196.0, 261.63),
              (87.31, 130.81, 174.61, 220.0), (98.0, 146.83, 196.0, 261.63))
    step = rate * 6
    overlap = rate * 2
    seconds = np.arange(step + overlap, dtype=np.float64) / rate
    fade = np.sin(np.linspace(0, np.pi / 2, overlap, endpoint=False)) ** 2
    envelope = np.ones(step + overlap)
    envelope[:overlap] = fade
    envelope[-overlap:] = 1 - fade
    music = np.zeros(len(chords) * step, dtype=np.float32)
    for index, chord in enumerate(chords):
        pad = np.zeros(step + overlap)
        for voice, pitch in enumerate(chord):
            angle = 2 * np.pi * pitch * seconds
            tremolo = 0.87 + 0.13 * np.sin(2 * np.pi * (0.08 + 0.02 * voice) * seconds + voice)
            pad += tremolo * (np.sin(angle + voice) + 0.12 * np.sin(2 * angle + voice)) / (1 + 0.25 * voice)
        pad *= envelope
        start = index * step
        available = min(len(pad), len(music) - start)
        music[start:start + available] += pad[:available]
        music[:len(pad) - available] += pad[available:]
    music *= 0.75 / np.max(np.abs(music))
    return music


class AwakeMusic:
    def __init__(self, on_error):
        self.on_error = on_error
        self.condition = threading.Condition()
        self.level = 0
        self.closed = False
        self.thread = None

    def set_volume(self, percent):
        """Set the music level. A level of zero leaves the output stream idle."""
        with self.condition:
            if self.closed:
                return
            self.level = min(MAX_AWAKE_MUSIC_VOLUME, max(0, percent)) / 100
            if self.level and self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
            self.condition.notify()

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify()

    def _run(self):
        music = None
        sample_rate = 0
        cursor = 0
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.level > 0)
                if self.closed:
                    return
            try:
                import sounddevice as sd

                rate = round(sd.query_devices(kind="output")["default_samplerate"])
                if sample_rate != rate:
                    music = ambient_loop(rate)
                    sample_rate, cursor = rate, 0
                with sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="low") as stream:
                    cursor = self._play(stream, music, cursor, rate)
            except Exception as error:
                with self.condition:
                    self.level = 0
                self.on_error(str(error))

    def _play(self, stream, music, cursor, rate):
        import numpy as np

        block = max(1, rate // 50)
        gain = 0.0
        while True:
            with self.condition:
                target = 0 if self.closed else self.level
            if target == 0 and gain == 0:
                return cursor
            end = min(cursor + block, len(music))
            envelope = np.linspace(gain, target, end - cursor, dtype=np.float32)
            stream.write(music[cursor:end] * envelope)
            cursor = end % len(music)
            gain = target
