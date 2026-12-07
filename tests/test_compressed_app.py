"""Choosing the compressed voice, through the real app code, with stand-ins for the engine and models."""
import json
import threading
import time
from dataclasses import replace

import pytest

import quack
import quack_audio
import quack_timing
from quack_config import EXPRESSIVE_ENGINE, Settings
from quack_gguf import NEEDED_FILES, StreamedAudio
from quack_preferences import Preferences
from tests.test_gui import app  # noqa: F401  (the temporary-data app fixture)


class Engine:
    """Stands in for CompressedVoice."""

    def __init__(self, folder, calls, problem=""):
        self.calls, self.problem = calls, problem
        self.failed, self.closed = "", False

    def start(self):
        self.calls.append("start")

    def stream(self, text, speaker, instruct, cancelled=None):
        if self.problem:
            self.failed = self.problem
            raise RuntimeError(self.problem)
        self.calls.append(text)
        audio = StreamedAudio(cancelled)
        audio.feed(bytes(4800))
        audio.finish(generate=0.02)
        return audio

    def cancel(self):
        self.calls.append("cancel")

    def unload(self):
        self.calls.append("unload")

    def close(self):
        self.closed = True


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "voice"
    for name in NEEDED_FILES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).touch()
    return folder


def chosen(folder, **changes):
    values = {"speech_engine": EXPRESSIVE_ENGINE, "qwen_device": "CUDA", "qwen_speaker": "Vivian",
              "compressed_qwen_voice": True, "compressed_voice_folder": str(folder),
              "cpu_chat_for_qwen_cuda": True}
    return Settings(**{**values, **changes})


def use(app, settings, monkeypatch, problem=""):  # noqa: F811
    calls = []
    monkeypatch.setattr(quack_audio, "CompressedVoice", lambda folder: Engine(folder, calls, problem))
    monkeypatch.setattr(app.chat, "preload", lambda: calls.append("chat loaded"))
    monkeypatch.setattr(app.chat, "unload", lambda model=None: calls.append("chat unloaded"))
    app.settings = settings
    app.speech = quack_audio.Speech(settings, on_notice=lambda note: app.events.put(("NOTICE", note)))
    app.place_chat_model()
    app.voice_ready = True
    return calls


def settle(app, done):  # noqa: F811
    deadline = time.monotonic() + 10
    while not done() and time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert done()


def test_only_for_the_expressive_voice_on_cuda(folder):
    assert chosen(folder).compressed_voice_selected
    assert not chosen(folder, qwen_device="CPU").compressed_voice_selected
    assert not chosen(folder, speech_engine="Piper").compressed_voice_selected
    assert not Settings().compressed_voice_selected  # Off unless asked for.
    assert quack_audio.compressed_voice_ready(chosen(folder))
    assert not quack_audio.compressed_voice_ready(chosen(folder / "elsewhere"))


def test_reply_streams_with_chat_on_the_gpu(app, folder, tmp_path, monkeypatch):  # noqa: F811
    log = tmp_path / "speed.jsonl"
    monkeypatch.setattr(quack_timing, "TIMING_PATH", log)
    calls = use(app, chosen(folder), monkeypatch)
    assert not app.chat.cpu_only and app.chat.keep_alive == quack.AWAKE_KEEP_ALIVE
    played = []

    def reply(text, *, on_sentence=None, **_options):
        for sentence in ("One thing.", "And another."):
            on_sentence(sentence)
        return "One thing. And another."

    def play(playback, audio, text, on_start=None):
        on_start()
        while pcm := audio.readframes(480):
            played.append(len(pcm))

    monkeypatch.setattr(app.chat, "reply", reply)
    monkeypatch.setattr(quack.ReplyPlayback, "play", play)
    app.start_turn(text="Tell me two things")
    settle(app, lambda: not app.busy)

    assert [call for call in calls if call != "cancel"] == ["One thing.", "And another."]
    assert sum(played) == 2 * 4800 and "cancel" in calls
    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["compressed"] and not record["chat_on_cpu"]
    assert record["audio_s"] == pytest.approx(0.2) and record["voice_per_audio_s"] == pytest.approx(0.2)


def test_a_broken_engine_falls_back_with_chat_on_the_cpu(app, folder, monkeypatch):  # noqa: F811
    use(app, chosen(folder), monkeypatch, problem="Out of GPU memory.")
    monkeypatch.setattr(app.speech, "to_wav", lambda text, **_options: b"standard voice")
    assert app.speech.synthesize("Hello.") == b"standard voice"
    assert app.speech.synthesize("Again.") == b"standard voice"
    assert not app.speech.streaming
    app.place_chat_model()
    assert app.chat.cpu_only
    notices = []
    while not app.events.empty():
        notices.append(app.events.get())
    assert len(notices) == 1 and "Out of GPU memory." in notices[0][1]


def test_missing_files_use_the_standard_voice(app, folder, monkeypatch):  # noqa: F811
    use(app, chosen(folder / "elsewhere"), monkeypatch)
    monkeypatch.setattr(app.speech, "to_wav", lambda text, **_options: b"standard voice")
    assert app.chat.cpu_only
    assert app.speech.synthesize("Hello.") == b"standard voice"
    assert "missing" in app.events.get()[1]


def test_models_load_on_waking_and_unload_on_sleeping(app, folder, monkeypatch):  # noqa: F811
    calls = use(app, chosen(folder, wake_phrase="Apple Pie"), monkeypatch)
    monkeypatch.setattr(quack.threading, "Thread",
                        lambda target, args=(), kwargs=None, daemon=None: type(
                            "Now", (), {"start": lambda self: target(*args, **(kwargs or {}))})())
    monkeypatch.setattr(app, "play_wake_feedback", lambda *_args: None)
    app.wake_gate = quack.WakeGate("Apple Pie", "Go to sleep")
    app.handle_wake_text(app.wake_gate, "Apple pie.")
    assert calls == ["start", "chat loaded"]
    calls.clear()
    app.handle_wake_text(app.wake_gate, "Go to sleep.")
    assert calls == ["unload", "chat unloaded"]


def test_nothing_is_preloaded_without_the_option(app, folder, monkeypatch):  # noqa: F811
    calls = use(app, replace(chosen(folder), compressed_qwen_voice=False), monkeypatch)
    app.warm_up()
    app.release_models()
    assert calls == [] and app.chat.cpu_only and app.chat.keep_alive == "5m"


def test_settings_offer_the_option_and_check_the_folder(app, folder, monkeypatch):  # noqa: F811
    started = threading.Event()
    app.settings = replace(chosen(folder), compressed_qwen_voice=False, setup_check_ollama=False)
    app.settings_active = True
    window = Preferences(app)
    monkeypatch.setattr(app, "apply_settings", lambda settings: started.set())
    try:
        window.window.update()
        assert str(window.compressed_option["state"]) == "normal" and not window.folder_row.winfo_manager()
        window.compressed_option.invoke()
        window.window.update()
        assert window.folder_row.winfo_manager() == "grid" and "ready" in window.voice_status["text"]
        window.vars["compressed_voice_folder"].set(str(folder / "elsewhere"))
        window.apply()
        assert "missing" in window.status.get() and not started.is_set()
        window.vars["compressed_voice_folder"].set(str(folder))
        window.vars["qwen_device"].set("CPU")
        window.sync()
        assert str(window.compressed_option["state"]) == "disabled"
    finally:
        if window.window.winfo_exists():
            window.close()
