"""The Qwen voice process, with stand-ins for the model libraries."""
import base64
import io
import json
import queue
import sys
import threading
import time
import types

import quack_qwen
from quack_config import Settings


def test_reports_load_and_generation_time(monkeypatch):
    class Model:
        @classmethod
        def from_pretrained(cls, *_args, **_options):
            time.sleep(0.05)
            return cls()

        def generate_custom_voice(self, **_request):
            time.sleep(0.02)
            return [[0.0]], 16000

    modules = {
        "torch": types.SimpleNamespace(float32="float32"),
        "qwen_tts": types.SimpleNamespace(Qwen3TTSModel=Model),
        "soundfile": types.SimpleNamespace(write=lambda output, *_args, **_options: output.write(b"wav")),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    request = json.dumps({"text": "Hi.", "speaker": "Ryan", "instruct": None}) + "\n"
    answers = io.StringIO()
    monkeypatch.setattr(sys, "stdin", io.StringIO(request * 2))
    monkeypatch.setattr(sys, "stdout", answers)
    quack_qwen._serve("model", "CPU")
    first, second = (json.loads(line.removeprefix(quack_qwen.PREFIX)) for line in answers.getvalue().splitlines())
    assert "error" not in first and first["load"] >= 0.04 and first["generate"] >= 0.01
    assert second["load"] == 0.0


def test_stopping_a_reply_keeps_the_voice_loaded(monkeypatch):
    voice = quack_qwen.QwenVoice(Settings(speech_engine="Qwen3-TTS 1.7B CustomVoice"))
    answers, written, started = queue.Queue(), [], []
    process = types.SimpleNamespace(
        poll=lambda: None, terminate=lambda: written.append("terminated"),
        stdin=types.SimpleNamespace(write=written.append, flush=lambda: None, close=lambda: None),
    )

    def start():
        started.append(True)
        voice.process, voice.answers = process, answers
        return process, answers

    monkeypatch.setattr(voice, "_start", start)
    stop = threading.Event()
    threading.Timer(0.05, stop.set).start()
    assert voice.to_wav("The reply being stopped.", cancelled=stop) is None

    # The old sentence finishes after the stop, then the next one is answered.
    for audio in (b"old", b"new"):
        answers.put(json.dumps({"wav": base64.b64encode(audio).decode("ascii"), "load": 0.0, "generate": 0.1}))
    assert voice.to_wav("The next question.", cancelled=threading.Event()) == b"new"
    assert started == [True] and "terminated" not in written
