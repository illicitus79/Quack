import io
import threading
import time
import wave

from quack_wake import words


class ReplyPlayback:
    def __init__(self):
        self.stopped = threading.Event()
        self.started = threading.Event()
        self.finished = threading.Event()
        self.resumed = threading.Event()
        self.resumed.set()
        self.lock = threading.Lock()
        self.current_words = ()
        self.recent_words = ()
        self.recent_until = 0

    @property
    def paused(self):
        return not self.resumed.is_set()

    def command(self, action):
        with self.lock:
            if self.stopped.is_set() or self.finished.is_set():
                return False
            if action == "stop":
                self.stopped.set()
                self.resumed.set()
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

    def finish(self):
        with self.lock:
            self.finished.set()

    def heard_command(self, text):
        heard = words(text)
        command = heard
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
        if command == ("continue",):
            command = ("resume",)
        if command not in {("stop",), ("pause",), ("resume",)}:
            return None
        with self.lock:
            recent = self.recent_words if time.monotonic() < self.recent_until else ()
            for spoken in (self.current_words, recent):
                if any(spoken[index:index + len(heard)] == heard for index in range(len(spoken))):
                    return None
        return command[0]

    def play(self, wav_data, text):
        import sounddevice as sd

        if not self.wait_to_play():
            return
        with wave.open(io.BytesIO(wav_data), "rb") as wav:
            channels, rate = wav.getnchannels(), wav.getframerate()
            widths = {1: "uint8", 2: "int16", 3: "int24", 4: "int32"}
            dtype = widths[wav.getsampwidth()]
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
                        output.write(pcm)
                    if self.stopped.is_set():
                        output.abort()
            finally:
                with self.lock:
                    self.recent_words = self.current_words
                    self.recent_until = time.monotonic() + 1.6
                    self.current_words = ()
